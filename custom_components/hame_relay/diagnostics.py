"""Diagnostics support for Hame Relay."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_PASSWORD, CONF_USERNAME, DOMAIN
from .coordinator import HameRelayCoordinator

TO_REDACT = {
    CONF_USERNAME,
    CONF_PASSWORD,
    "token",
    "salt",
    "remote_id",
    "mac",
    "device_id",
    "wifi_ssid",
    "ip_address",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry with sensitive fields redacted."""
    coordinator: HameRelayCoordinator = hass.data[DOMAIN][entry.entry_id]

    devices_info: list[dict[str, Any]] = []
    for key, dev in coordinator.devices.items():
        devices_info.append(
            {
                "name": dev.name,
                "type": dev.device_type,
                "mac": dev.mac,
                "version": dev.version_text or str(dev.version),
                "broker_id": dev.broker_id,
                "available": coordinator.is_device_available(key),
                "state": coordinator.get_device_state(key),
            }
        )

    return async_redact_data(
        {
            "entry_data": dict(entry.data),
            "entry_options": dict(entry.options),
            "cloud_connected": coordinator.cloud_client.is_connected,
            "active_device_count": len(coordinator.devices),
            "ignored_device_count": len(coordinator.cloud_client.ignored_devices),
            "devices": devices_info,
        },
        TO_REDACT,
    )
