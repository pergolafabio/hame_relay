"""Select platform for Hame Relay."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import HameRelayCoordinator
from .entity import HameRelayEntity
from .hame_api import CloudDeviceInfo
from .protocol import DeviceFamily, EntitySpec


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hame Relay select entities."""
    coordinator: HameRelayCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[HameRelaySelect] = []
    for key, dev in coordinator.devices.items():
        family = coordinator.families[key]
        for spec in family.entities:
            if spec.kind == "select":
                entities.append(HameRelaySelect(coordinator, dev, family, spec))
    async_add_entities(entities)


class HameRelaySelect(HameRelayEntity, SelectEntity):
    """Native Home Assistant select entity controlling a Hame/Marstek mode."""

    def __init__(
        self,
        coordinator: HameRelayCoordinator,
        device: CloudDeviceInfo,
        family: DeviceFamily,
        spec: EntitySpec,
    ) -> None:
        super().__init__(coordinator, device, family, spec)
        self._attr_options = list(spec.options)

    @property
    def current_option(self) -> str | None:
        """Return the currently selected option."""
        val = self._state_value
        if val is None:
            return None
        text = str(val)
        return text if text in self._attr_options else None

    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        await self.coordinator.async_send_command(self._device_key, self._spec, option)
