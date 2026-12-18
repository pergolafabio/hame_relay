"""Binary sensor platform for Hame Relay."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import HameRelayCoordinator
from .entity import HameRelayEntity
from .hame_api import CloudDeviceInfo
from .protocol import DeviceFamily, EntitySpec

_BINARY_DEVICE_CLASS_MAP: dict[str, BinarySensorDeviceClass] = {
    "connectivity": BinarySensorDeviceClass.CONNECTIVITY,
    "power": BinarySensorDeviceClass.POWER,
    "problem": BinarySensorDeviceClass.PROBLEM,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hame Relay binary sensor entities."""
    coordinator: HameRelayCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[HameRelayBinarySensor] = []
    for key, dev in coordinator.devices.items():
        family = coordinator.families[key]
        for spec in family.entities:
            if spec.kind == "binary_sensor":
                entities.append(HameRelayBinarySensor(coordinator, dev, family, spec))
    async_add_entities(entities)


class HameRelayBinarySensor(HameRelayEntity, BinarySensorEntity):
    """Native Home Assistant binary sensor for a Hame/Marstek device flag."""

    def __init__(
        self,
        coordinator: HameRelayCoordinator,
        device: CloudDeviceInfo,
        family: DeviceFamily,
        spec: EntitySpec,
    ) -> None:
        super().__init__(coordinator, device, family, spec)
        if spec.device_class in _BINARY_DEVICE_CLASS_MAP:
            self._attr_device_class = _BINARY_DEVICE_CLASS_MAP[spec.device_class]

    @property
    def is_on(self) -> bool | None:
        """Return True if the binary sensor is on."""
        val = self._state_value
        return None if val is None else bool(val)
