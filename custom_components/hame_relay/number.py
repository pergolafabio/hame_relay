"""Number platform for Hame Relay."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import HameRelayCoordinator
from .entity import HameRelayEntity
from .hame_api import CloudDeviceInfo
from .protocol import DeviceFamily, EntitySpec

_NUMBER_DEVICE_CLASS_MAP: dict[str, NumberDeviceClass] = {
    "power": NumberDeviceClass.POWER,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hame Relay number entities."""
    coordinator: HameRelayCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[HameRelayNumber] = []
    for key, dev in coordinator.devices.items():
        family = coordinator.families[key]
        for spec in family.entities:
            if spec.kind == "number":
                entities.append(HameRelayNumber(coordinator, dev, family, spec))
    async_add_entities(entities)


class HameRelayNumber(HameRelayEntity, NumberEntity):
    """Native Home Assistant number entity controlling a numeric Hame/Marstek setting."""

    def __init__(
        self,
        coordinator: HameRelayCoordinator,
        device: CloudDeviceInfo,
        family: DeviceFamily,
        spec: EntitySpec,
    ) -> None:
        super().__init__(coordinator, device, family, spec)
        if spec.device_class in _NUMBER_DEVICE_CLASS_MAP:
            self._attr_device_class = _NUMBER_DEVICE_CLASS_MAP[spec.device_class]
        self._attr_native_unit_of_measurement = spec.unit
        if spec.min_value is not None:
            self._attr_native_min_value = spec.min_value
        if spec.max_value is not None:
            self._attr_native_max_value = spec.max_value
        self._attr_native_step = spec.step

    @property
    def native_value(self) -> float | None:
        """Return the current numeric value."""
        val = self._state_value
        if val is None:
            return None
        try:
            return float(val)
        except (ValueError, TypeError):
            return None

    async def async_set_native_value(self, value: float) -> None:
        """Set a new numeric value."""
        await self.coordinator.async_send_command(self._device_key, self._spec, value)
