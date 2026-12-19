"""Coordinator for the Hame Relay direct cloud integration."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .cloud_client import BrokerConfig, HameCloudClient
from .const import (
    CONF_ALLOWED_TIMEOUTS,
    CONF_DEFAULT_BROKER_ID,
    CONF_POLL_CELL_DATA,
    CONF_POLLING_INTERVAL,
    DEFAULT_ALLOWED_TIMEOUTS,
    DEFAULT_BROKER_ID,
    DEFAULT_POLL_CELL_DATA,
    DEFAULT_POLLING_INTERVAL,
    DOMAIN,
    MONOTONIC_RESET_CONFIRMATIONS,
)
from .hame_api import CloudDeviceInfo
from .protocol import (
    DeviceFamily,
    EntitySpec,
    FieldSpec,
    get_device_family,
    parse_message_fields,
)
from .transforms import parse_raw_payload

_LOGGER = logging.getLogger(__name__)


class HameRelayCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Coordinates direct Hame Cloud telemetry, polling, and commands."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        brokers: dict[str, BrokerConfig],
        devices: list[CloudDeviceInfo],
    ) -> None:
        self.entry = entry
        self.polling_interval = int(
            entry.options.get(
                CONF_POLLING_INTERVAL,
                entry.data.get(CONF_POLLING_INTERVAL, DEFAULT_POLLING_INTERVAL),
            )
        )
        self.allowed_timeouts = int(
            entry.options.get(
                CONF_ALLOWED_TIMEOUTS,
                entry.data.get(CONF_ALLOWED_TIMEOUTS, DEFAULT_ALLOWED_TIMEOUTS),
            )
        )
        self.poll_cell_data = bool(
            entry.options.get(
                CONF_POLL_CELL_DATA,
                entry.data.get(CONF_POLL_CELL_DATA, DEFAULT_POLL_CELL_DATA),
            )
        )
        default_broker_id = str(
            entry.options.get(
                CONF_DEFAULT_BROKER_ID,
                entry.data.get(CONF_DEFAULT_BROKER_ID, DEFAULT_BROKER_ID),
            )
        )

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=self.polling_interval),
        )

        self.devices: dict[str, CloudDeviceInfo] = {}
        self.families: dict[str, DeviceFamily] = {}
        self._states: dict[str, dict[str, Any]] = {}
        self._last_seen: dict[str, float] = {}
        self._has_polled: set[str] = set()
        self._missed_polls: dict[str, int] = {}
        self._last_msg_poll: dict[tuple[str, str], float] = {}
        self._monotonic_below_count: dict[tuple[str, str], int] = {}
        self._refresh_tasks: dict[str, asyncio.Task[None]] = {}

        supported_devices: list[CloudDeviceInfo] = []
        for dev in devices:
            family = get_device_family(dev.device_type)
            if family is None:
                _LOGGER.warning(
                    "Device %s (%s) has unsupported device type; skipping entity creation",
                    dev.device_id,
                    dev.device_type,
                )
                continue
            if family.beta:
                _LOGGER.info(
                    "Device %s (%s) uses beta protocol definition (%s)",
                    dev.device_id,
                    dev.device_type,
                    family.model_name,
                )
            supported_devices.append(dev)

        self.cloud_client = HameCloudClient(
            brokers=brokers,
            devices=supported_devices,
            loop=hass.loop,
            on_device_message=self._handle_device_message,
            default_broker_id=default_broker_id,
            on_connection_change=self._handle_connection_change,
        )

        for dev in self.cloud_client.active_devices:
            family = get_device_family(dev.device_type)
            assert family is not None
            key = dev.device_key
            self.devices[key] = dev
            self.families[key] = family
            self._states[key] = {
                "firmware_version": dev.version_text or str(dev.version),
            }
            self._missed_polls[key] = 0

        self.data = self._states

    async def async_start(self) -> None:
        """Start cloud broker connections and trigger initial poll."""
        if not self.devices:
            _LOGGER.warning("No supported Hame/Marstek devices found to monitor")
            return
        await self.hass.async_add_executor_job(self.cloud_client.start)
        # Wait briefly for TLS handshake before first poll
        for _ in range(20):
            if self.cloud_client.is_connected:
                break
            await asyncio.sleep(0.25)
        if not self.cloud_client.is_connected:
            _LOGGER.warning(
                "Hame cloud broker not yet connected after initial 5s wait; "
                "will continue reconnecting in the background"
            )
        await self._poll_all_devices()

    def _handle_connection_change(self, broker_id: str, connected: bool) -> None:
        """Refresh entity availability immediately when broker connection state changes."""
        _LOGGER.debug(
            "[%s] Cloud connection state changed: connected=%s", broker_id, connected
        )
        self.async_set_updated_data(dict(self._states))

    async def async_stop(self) -> None:
        """Stop cloud broker connections and cancel pending tasks."""
        for task in self._refresh_tasks.values():
            task.cancel()
        self._refresh_tasks.clear()
        await self.hass.async_add_executor_job(self.cloud_client.stop)

    def is_device_available(self, device_key: str) -> bool:
        """Return True if the cloud connection is up and device has not timed out."""
        if not self.cloud_client.is_connected:
            return False
        if device_key not in self._last_seen:
            # Before first reply, stay available until allowed_timeouts exceeded
            return self._missed_polls.get(device_key, 0) < self.allowed_timeouts
        return self._missed_polls.get(device_key, 0) < self.allowed_timeouts

    def get_device_state(self, device_key: str) -> dict[str, Any]:
        """Return the latest parsed state dict for a device."""
        return self._states.get(device_key, {})

    def _apply_monotonic_guard(
        self,
        device_key: str,
        current_state: dict[str, Any],
        candidate: dict[str, Any],
        fields: tuple[FieldSpec, ...],
    ) -> dict[str, Any]:
        """Protect monotonic cumulative counters from transient corrupt drops."""
        guarded = dict(candidate)
        for spec in fields:
            if not spec.monotonic or spec.state_key not in guarded:
                continue
            new_val = guarded[spec.state_key]
            prev_val = current_state.get(spec.state_key)
            if not isinstance(new_val, (int, float)) or not isinstance(prev_val, (int, float)):
                continue

            counter_key = (device_key, spec.state_key)
            if new_val >= prev_val:
                self._monotonic_below_count.pop(counter_key, None)
                continue

            drop = prev_val - new_val
            if (
                spec.monotonic_hold_drops_up_to is not None
                and drop <= spec.monotonic_hold_drops_up_to
            ):
                guarded[spec.state_key] = prev_val
                continue

            count = self._monotonic_below_count.get(counter_key, 0) + 1
            if count <= MONOTONIC_RESET_CONFIRMATIONS:
                self._monotonic_below_count[counter_key] = count
                guarded[spec.state_key] = prev_val
            else:
                # Confirmed genuine reset (e.g. daily/monthly rollover or reboot)
                self._monotonic_below_count.pop(counter_key, None)

        return guarded

    def _handle_device_message(self, device: CloudDeviceInfo, payload: str) -> None:
        """Process an inbound telemetry payload from the Hame cloud broker."""
        key = device.device_key
        family = self.families.get(key)
        if family is None:
            return

        try:
            values = parse_raw_payload(payload)
            if not values:
                return

            state = self._states.setdefault(key, {})
            updated = False

            for msg_spec in family.messages:
                if not msg_spec.is_message(values):
                    continue

                parsed = parse_message_fields(values, msg_spec.fields)
                guarded = self._apply_monotonic_guard(key, state, parsed, msg_spec.fields)
                state.update(guarded)
                state["last_update"] = datetime.now(UTC)
                updated = True

                if msg_spec.controls_availability:
                    was_offline = self._missed_polls.get(key, 0) >= self.allowed_timeouts
                    self._last_seen[key] = time.monotonic()
                    self._missed_polls[key] = 0
                    if was_offline:
                        _LOGGER.info("Device %s (%s) is back online", device.name, key)

            if updated:
                self.async_set_updated_data(dict(self._states))
        except Exception:
            _LOGGER.exception(
                "Error processing telemetry payload for %s: %.200s", key, payload
            )

    async def _poll_all_devices(self) -> None:
        """Send poll payloads to every active device."""
        now = time.monotonic()
        for key, dev in self.devices.items():
            family = self.families[key]
            state = self._states.get(key, {})

            # Track missed runtime replies for availability (only after first poll)
            if key in self._has_polled:
                last_seen = self._last_seen.get(key)
                if last_seen is None or (now - last_seen) >= self.polling_interval:
                    prev_missed = self._missed_polls.get(key, 0)
                    new_missed = prev_missed + 1
                    self._missed_polls[key] = new_missed
                    if prev_missed < self.allowed_timeouts <= new_missed:
                        _LOGGER.warning(
                            "Device %s (%s) marked offline after %d consecutive missed polls",
                            dev.name,
                            key,
                            new_missed,
                        )
            self._has_polled.add(key)

            for msg_spec in family.messages:
                if msg_spec.is_cell_data and not self.poll_cell_data:
                    continue
                if msg_spec.should_poll is not None and not msg_spec.should_poll(
                    state, dev.device_type
                ):
                    continue
                if msg_spec.min_poll_interval > 0:
                    last_polled = self._last_msg_poll.get((key, msg_spec.name), 0.0)
                    if (now - last_polled) < msg_spec.min_poll_interval:
                        continue

                self.cloud_client.publish_command(dev, msg_spec.poll_payload)
                self._last_msg_poll[(key, msg_spec.name)] = now
                await asyncio.sleep(0.1)

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        """Periodic coordinator tick: poll devices and refresh entity availability."""
        await self._poll_all_devices()
        return dict(self._states)

    async def async_send_command(
        self, device_key: str, spec: EntitySpec, value: Any
    ) -> None:
        """Build and publish a control command directly to the Hame cloud broker."""
        dev = self.devices.get(device_key)
        if dev is None or spec.command_builder is None:
            return

        state = self._states.setdefault(device_key, {})
        try:
            payload = spec.command_builder(value, state, dev.device_type)
        except Exception as err:
            _LOGGER.exception(
                "Command builder failed for %s.%s (value=%r)",
                device_key,
                spec.key,
                value,
            )
            raise HomeAssistantError(
                f"Failed to build command for {spec.name}: {err}"
            ) from err

        if not payload:
            _LOGGER.warning(
                "Command builder for %s.%s returned no payload for value %r",
                device_key,
                spec.key,
                value,
            )
            return

        _LOGGER.debug("Sending cloud command to %s: %s", device_key, payload)
        if not self.cloud_client.publish_command(dev, payload):
            _LOGGER.warning(
                "Could not send command '%s' to %s: Hame cloud broker is not connected",
                spec.key,
                device_key,
            )
            raise HomeAssistantError(
                f"Cannot send '{spec.name}' to {dev.name}: Hame cloud broker is disconnected"
            )

        if spec.optimistic_update is not None:
            state.update(spec.optimistic_update(value, state))
            self.async_set_updated_data(dict(self._states))

        # Schedule a quick follow-up runtime poll unless this was already a refresh
        if spec.key != "refresh":
            self._schedule_followup_refresh(device_key)

    def _schedule_followup_refresh(self, device_key: str) -> None:
        existing = self._refresh_tasks.get(device_key)
        if existing and not existing.done():
            existing.cancel()

        async def _delayed_refresh() -> None:
            try:
                await asyncio.sleep(1.5)
                dev = self.devices.get(device_key)
                family = self.families.get(device_key)
                if dev and family:
                    for msg in family.messages:
                        if msg.controls_availability:
                            self.cloud_client.publish_command(dev, msg.poll_payload)
                            break
            except asyncio.CancelledError:
                return
            except Exception:
                _LOGGER.debug(
                    "Follow-up refresh failed for %s", device_key, exc_info=True
                )

        self._refresh_tasks[device_key] = self.hass.async_create_task(_delayed_refresh())
