"""Shared entity base for the trip_count integration."""

from typing import TYPE_CHECKING

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import Entity

from .const import DOMAIN

if TYPE_CHECKING:
    from . import TripCountData


class TripCountEntity(Entity):
    """Base entity for all entities provided by trip_count."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the entity."""
        self._manager = manager
        # No explicit device name: a primary device without a name takes
        # the config entry title (device_registry), which is empty here so
        # the UI falls back to the integration name. The device label thus
        # follows the user's language instead of a hard-coded string.
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, manager.entry.entry_id)},
            manufacturer="Trip Count",
            model="Local statistics",
        )

    async def async_added_to_hass(self) -> None:
        """Register with the runtime manager when added to Home Assistant."""
        await super().async_added_to_hass()
        self._manager.register_entity(self)

    async def async_will_remove_from_hass(self) -> None:
        """Unregister from the runtime manager when removed."""
        self._manager.unregister_entity(self)
        await super().async_will_remove_from_hass()
