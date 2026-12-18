"""Button platform for Hame Relay."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import HameRelayCoordinator
from .entity import HameRelayEntity
from .hame_api import CloudDeviceInfo
from .protocol import DeviceFamily, EntitySpec

_BUTTON_DEVICE_CLASS_MAP: dict[str, ButtonDeviceClass] = {
    "restart": ButtonDeviceClass.RESTART,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hame Relay button entities."""
    coordinator: HameRelayCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[HameRelayButton] = []
    for key, dev in coordinator.devices.items():
        family = coordinator.families[key]
        for spec in family.entities:
            if spec.kind == "button":
                entities.append(HameRelayButton(coordinator, dev, family, spec))
    async_add_entities(entities)


class HameRelayButton(HameRelayEntity, ButtonEntity):
    """Native Home Assistant button triggering a Hame/Marstek action."""

    def __init__(
        self,
        coordinator: HameRelayCoordinator,
        device: CloudDeviceInfo,
        family: DeviceFamily,
        spec: EntitySpec,
    ) -> None:
        super().__init__(coordinator, device, family, spec)
        if spec.device_class in _BUTTON_DEVICE_CLASS_MAP:
            self._attr_device_class = _BUTTON_DEVICE_CLASS_MAP[spec.device_class]

    async def async_press(self) -> None:
        """Trigger the button action."""
        await self.coordinator.async_send_command(self._device_key, self._spec, "PRESS")
