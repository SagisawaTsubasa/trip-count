"""Switch for the trip_count integration."""

from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DATA_CLEANABLE, DOMAIN
from .entity import TripCountEntity

if TYPE_CHECKING:
    from . import TripCountData


class TripCountCleanableSwitch(TripCountEntity, SwitchEntity):
    """Switch indicating whether the home is ready to be cleaned."""

    _attr_icon = "mdi:broom"
    _attr_translation_key = "cleanable"

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the switch."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_cleanable"

    @property
    def is_on(self) -> bool:
        """Return whether the home is marked as cleanable."""
        return bool(self._manager.data.get(DATA_CLEANABLE, False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        await self._manager.async_set_cleanable(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        await self._manager.async_set_cleanable(False)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up trip_count switch from a config entry."""
    manager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([TripCountCleanableSwitch(manager)])
