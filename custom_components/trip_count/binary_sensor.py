"""Binary sensor for the trip_count integration."""

from typing import TYPE_CHECKING, Any

import homeassistant.util.dt as dt_util
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import ATTR_DAY_N, ATTR_SINCE, DOMAIN
from .entity import TripCountEntity
from .logic import TRIP_START, current_trip_day_n, open_trip

if TYPE_CHECKING:
    from . import TripCountData


class TripCountTripBinarySensor(TripCountEntity, BinarySensorEntity):
    """Binary sensor reporting whether an away segment is currently open.

    No device_class on purpose: the two-layer model records EVERY away
    segment (groceries included), so ``is_on`` means "away from home",
    which is the REVERSE of the PRESENCE convention (HA 2026.1.3 source:
    "On means home, Off means away") — keeping it made the UI state
    translation claim the opposite of the actual state.
    """

    _attr_icon = "mdi:home-export-outline"
    _attr_translation_key = "trip_active"

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the trip binary sensor."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_trip_active"

    @property
    def is_on(self) -> bool:
        """Return whether a trip segment is currently open."""
        return open_trip(self._manager.data) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional state attributes."""
        trip = open_trip(self._manager.data)
        return {
            ATTR_SINCE: trip.get(TRIP_START) if trip is not None else None,
            ATTR_DAY_N: current_trip_day_n(self._manager.data, dt_util.now()),
        }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up trip_count binary sensor from a config entry."""
    manager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([TripCountTripBinarySensor(manager)])
