"""Switch platform for Hame Relay."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import HameRelayCoordinator
from .entity import HameRelayEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hame Relay switch entities."""
    coordinator: HameRelayCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[HameRelaySwitch] = []
    for key, dev in coordinator.devices.items():
        family = coordinator.families[key]
        for spec in family.entities:
            if spec.kind == "switch":
                entities.append(HameRelaySwitch(coordinator, dev, family, spec))
    async_add_entities(entities)


class HameRelaySwitch(HameRelayEntity, SwitchEntity):
    """Native Home Assistant switch controlling a Hame/Marstek setting."""

    @property
    def is_on(self) -> bool | None:
        """Return True if the switch is on."""
        val = self._state_value
        return None if val is None else bool(val)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        await self.coordinator.async_send_command(self._device_key, self._spec, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        await self.coordinator.async_send_command(self._device_key, self._spec, False)
