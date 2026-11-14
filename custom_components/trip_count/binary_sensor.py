"""Binary sensor for the trip_count integration."""

from typing import TYPE_CHECKING, Any, Dict

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import TripCountEntity
from .logic import DATA_TRIP_START

if TYPE_CHECKING:
    from . import TripCountData


class TripCountAwayBinarySensor(TripCountEntity, BinarySensorEntity):
    """Binary sensor reporting whether the user is away from home."""

    _attr_device_class = BinarySensorDeviceClass.PRESENCE
    _attr_icon = "mdi:home-export-outline"

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the binary sensor."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_away"
        self._attr_name = "离家状态"

    @property
    def is_on(self) -> bool:
        """Return whether the user is currently away."""
        return self._manager.is_away

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return additional state attributes."""
        return {"since": self._manager.data.get(DATA_TRIP_START)}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up trip_count binary sensor from a config entry."""
    manager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([TripCountAwayBinarySensor(manager)])
