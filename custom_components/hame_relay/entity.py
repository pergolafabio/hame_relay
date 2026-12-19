"""Base entity for Hame Relay devices."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HameRelayCoordinator
from .hame_api import CloudDeviceInfo
from .protocol import DeviceFamily, EntitySpec

_MAC_RE = re.compile(r"^[0-9a-fA-F]{12}$")

_CATEGORY_MAP: dict[str, EntityCategory] = {
    "config": EntityCategory.CONFIG,
    "diagnostic": EntityCategory.DIAGNOSTIC,
}


def format_hm2mqtt_mac(mac: str) -> str:
    """Format a 12-char hex MAC as 'AA:BB:CC:DD:EE:FF' (matching hm2mqtt)."""
    upper = mac.upper()
    return ":".join(upper[i : i + 2] for i in range(0, len(upper), 2))


def format_hm2mqtt_device_name(device_type: str, mac: str) -> str:
    """Return the exact default device name used by hm2mqtt."""
    return f"HAME Energy {device_type} {mac}"


class HameRelayEntity(CoordinatorEntity[HameRelayCoordinator]):
    """Shared base class for all Hame Relay entities."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: HameRelayCoordinator,
        device: CloudDeviceInfo,
        family: DeviceFamily,
        spec: EntitySpec,
    ) -> None:
        super().__init__(coordinator)
        self._device = device
        self._device_key = device.device_key
        self._family = family
        self._spec = spec

        self._attr_unique_id = f"{device.mac}_{spec.key}"
        self._attr_name = spec.name
        self._attr_icon = spec.icon
        self._attr_entity_registry_enabled_default = spec.enabled_by_default
        if spec.entity_category in _CATEGORY_MAP:
            self._attr_entity_category = _CATEGORY_MAP[spec.entity_category]

    @property
    def available(self) -> bool:
        """Return True if the device is online on the Hame cloud."""
        return self.coordinator.is_device_available(self._device_key)

    @property
    def device_info(self) -> DeviceInfo:
        """Return Home Assistant DeviceInfo matching tomquist/hm2mqtt discovery."""
        state = self.coordinator.get_device_state(self._device_key)
        sw_version = (
            state.get("firmware_version")
            or self._device.version_text
            or str(self._device.version)
        )
        connections = (
            {(CONNECTION_BLUETOOTH, format_hm2mqtt_mac(self._device.mac))}
            if _MAC_RE.match(self._device.mac)
            else set()
        )
        return DeviceInfo(
            identifiers={(DOMAIN, f"hame_energy_{self._device.mac}")},
            connections=connections,
            manufacturer="HAME Energy",
            model=self._family.model_name,
            model_id=self._device.device_type,
            name=format_hm2mqtt_device_name(self._device.device_type, self._device.mac),
            sw_version=str(sw_version),
        )

    @property
    def _state_value(self) -> Any:
        return self.coordinator.get_device_state(self._device_key).get(self._spec.key)
