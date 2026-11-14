"""Sensors for the trip_count integration."""

from typing import TYPE_CHECKING, Any, Dict, List

import homeassistant.util.dt as dt_util
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import DOMAIN
from .entity import TripCountEntity
from .logic import (
    DATA_DAILY_HOURS,
    DATA_DAYS,
    DATA_TRIP_START,
    current_trip_hours,
    today_hours,
    total_hours,
)

if TYPE_CHECKING:
    from . import TripCountData


class TripCountDaysSensor(TripCountEntity, SensorEntity):
    """Sensor for the number of days away in a specific year."""

    _attr_icon = "mdi:calendar-month-outline"
    _attr_native_unit_of_measurement = "d"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, manager: "TripCountData", year: int) -> None:
        """Initialize the day counter."""
        super().__init__(manager)
        self._year = year
        self._attr_unique_id = f"{manager.entry.entry_id}_days_{year}"
        self._attr_name = f"{year} 年离家天数"

    @property
    def native_value(self) -> StateType:
        """Return the days away for the year."""
        return self._manager.data.get(DATA_DAYS, {}).get(str(self._year), 0)

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return additional state attributes."""
        return {"years": dict(self._manager.data.get(DATA_DAYS, {}))}


class TripCountHoursSensor(TripCountEntity, SensorEntity):
    """Sensor for the hours away over the last seven days."""

    _attr_icon = "mdi:clock-outline"
    _attr_native_unit_of_measurement = "h"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the hour counter."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_hours_7d"
        self._attr_name = "近 7 天离家小时"

    @property
    def native_value(self) -> StateType:
        """Return the hours away over the last seven days."""
        return round(total_hours(self._manager.data, dt_util.now()), 1)

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Return additional state attributes."""
        data = self._manager.data
        now = dt_util.now()
        trip_start = data.get(DATA_TRIP_START)
        return {
            "今日离家小时": round(today_hours(data, now), 1),
            "近7天明细": {
                day: round(hours, 1)
                for day, hours in sorted(data.get(DATA_DAILY_HOURS, {}).items())
            },
            "本次出差开始": trip_start,
            "本次出差小时": (
                round(current_trip_hours(data, now), 1)
                if trip_start is not None
                else None
            ),
            "当前离家": self._manager.is_away,
        }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up trip_count sensors from a config entry."""
    manager = hass.data[DOMAIN][entry.entry_id]
    years = {int(year) for year in manager.data.get(DATA_DAYS, {})}
    years.add(manager.current_year)

    def add_year_sensors(new_years: List[int]) -> None:
        """Add sensors for newly seen years."""
        async_add_entities([TripCountDaysSensor(manager, year) for year in new_years])

    manager.set_sensor_add(add_year_sensors)
    manager.mark_sensor_years(years)
    async_add_entities([TripCountDaysSensor(manager, year) for year in sorted(years)])
    async_add_entities([TripCountHoursSensor(manager)])
