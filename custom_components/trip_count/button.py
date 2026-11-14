"""Buttons for the trip_count integration."""

from typing import TYPE_CHECKING

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import TripCountEntity

if TYPE_CHECKING:
    from . import TripCountData


class TripCountDepartButton(TripCountEntity, ButtonEntity):
    """Button that opens a trip segment when the user leaves home."""

    _attr_icon = "mdi:home-export-outline"
    _attr_translation_key = "depart"

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the depart button."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_depart"

    async def async_press(self) -> None:
        """Handle the button press."""
        await self._manager.async_depart()


class TripCountBackButton(TripCountEntity, ButtonEntity):
    """Button that closes the open trip segment when the user returns home."""

    _attr_icon = "mdi:home-import-outline"
    _attr_translation_key = "back"

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the back button."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_back"

    async def async_press(self) -> None:
        """Handle the button press."""
        await self._manager.async_back()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up trip_count buttons from a config entry."""
    manager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([TripCountDepartButton(manager), TripCountBackButton(manager)])
