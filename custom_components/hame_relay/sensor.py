"""Sensor platform for Hame Relay."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import HameRelayCoordinator
from .entity import HameRelayEntity
from .hame_api import CloudDeviceInfo
from .protocol import DeviceFamily, EntitySpec

_DEVICE_CLASS_MAP: dict[str, SensorDeviceClass] = {
    "battery": SensorDeviceClass.BATTERY,
    "current": SensorDeviceClass.CURRENT,
    "energy": SensorDeviceClass.ENERGY,
    "energy_storage": SensorDeviceClass.ENERGY_STORAGE,
    "frequency": SensorDeviceClass.FREQUENCY,
    "power": SensorDeviceClass.POWER,
    "signal_strength": SensorDeviceClass.SIGNAL_STRENGTH,
    "temperature": SensorDeviceClass.TEMPERATURE,
    "timestamp": SensorDeviceClass.TIMESTAMP,
    "voltage": SensorDeviceClass.VOLTAGE,
}

_STATE_CLASS_MAP: dict[str, SensorStateClass] = {
    "measurement": SensorStateClass.MEASUREMENT,
    "total": SensorStateClass.TOTAL,
    "total_increasing": SensorStateClass.TOTAL_INCREASING,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hame Relay sensor entities."""
    coordinator: HameRelayCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[HameRelaySensor] = []
    for key, dev in coordinator.devices.items():
        family = coordinator.families[key]
        for spec in family.entities:
            if spec.kind == "sensor":
                entities.append(HameRelaySensor(coordinator, dev, family, spec))
    async_add_entities(entities)


class HameRelaySensor(HameRelayEntity, SensorEntity):
    """Native Home Assistant sensor for a Hame/Marstek device metric."""

    def __init__(
        self,
        coordinator: HameRelayCoordinator,
        device: CloudDeviceInfo,
        family: DeviceFamily,
        spec: EntitySpec,
    ) -> None:
        super().__init__(coordinator, device, family, spec)
        if spec.device_class in _DEVICE_CLASS_MAP:
            self._attr_device_class = _DEVICE_CLASS_MAP[spec.device_class]
        if spec.state_class in _STATE_CLASS_MAP:
            self._attr_state_class = _STATE_CLASS_MAP[spec.state_class]
        self._attr_native_unit_of_measurement = spec.unit

    @property
    def native_value(self):
        """Return the current sensor value."""
        return self._state_value
