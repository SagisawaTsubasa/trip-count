"""Sensors for the trip_count integration."""

from typing import TYPE_CHECKING, Any

import homeassistant.util.dt as dt_util
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import DOMAIN
from .entity import TripCountEntity
from .logic import (
    TRIP_END,
    TRIP_START,
    days_by_month,
    days_by_year,
    longest_trip,
    trip_count,
    trip_judged_day_count,
    trips_per_year,
)

if TYPE_CHECKING:
    from . import TripCountData


class TripCountYearSensor(TripCountEntity, SensorEntity):
    """Sensor for the business days of a year (judge-point days)."""

    _attr_icon = "mdi:calendar-month-outline"
    _attr_native_unit_of_measurement = "d"
    # undo_day and judge_hour changes make this value DROPPABLE, so it is
    # a gauge, not a monotonic total: TOTAL would make the statistics
    # engine treat every decrease as a meter reset and sum the running
    # maxima (same rule as the longest sensor below).
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "year_days"

    def __init__(self, manager: "TripCountData", year: int) -> None:
        """Initialize the year day counter."""
        super().__init__(manager)
        self._year = year
        self._attr_unique_id = f"{manager.entry.entry_id}_days_{year}"
        # Fills the {year} placeholder of the translated entity name.
        self._attr_translation_placeholders = {"year": str(year)}

    @property
    def native_value(self) -> StateType:
        """Return the business days for the year."""
        return days_by_year(
            self._manager.data, dt_util.now(), self._manager.trip_judge_hour
        ).get(self._year, 0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional state attributes."""
        return {
            "years": days_by_year(
                self._manager.data, dt_util.now(), self._manager.trip_judge_hour
            )
        }


class TripCountMonthSensor(TripCountEntity, SensorEntity):
    """Sensor for the business days in the current month."""

    _attr_icon = "mdi:calendar-today-outline"
    _attr_native_unit_of_measurement = "d"
    # Droppable gauge — see TripCountYearSensor.
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "month_days"

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the month day counter."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_days_month"

    @property
    def native_value(self) -> StateType:
        """Return the business days in the current month."""
        now = dt_util.now()
        return days_by_month(
            self._manager.data, now, self._manager.trip_judge_hour, now.year
        ).get(now.month, 0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the monthly breakdown of the current year."""
        now = dt_util.now()
        months = days_by_month(
            self._manager.data, now, self._manager.trip_judge_hour, now.year
        )
        return {
            "months": {
                f"{now.year}-{month:02d}": months.get(month, 0)
                for month in range(1, 13)
            }
        }


class TripCountTripsSensor(TripCountEntity, SensorEntity):
    """Sensor for the number of business trips (point-crossing segments)."""

    _attr_icon = "mdi:bag-suitcase-outline"
    # No unit: a hard-coded Chinese unit would leak into non-zh UIs, and
    # the translated name already says 出差次数 / Business trips.
    # Droppable gauge — see TripCountYearSensor.
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "trips"

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the trip counter."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_trips"

    @property
    def native_value(self) -> StateType:
        """Return the number of business trips (segments crossing a point)."""
        return trip_count(
            self._manager.data, dt_util.now(), self._manager.trip_judge_hour
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the per-year trip counts."""
        return {
            "years": trips_per_year(
                self._manager.data, dt_util.now(), self._manager.trip_judge_hour
            )
        }


class TripCountLongestSensor(TripCountEntity, SensorEntity):
    """Sensor for the length of the longest single trip in days."""

    _attr_icon = "mdi:calendar-expand-horizontal"
    _attr_native_unit_of_measurement = "d"
    # The longest trip can shrink again via undo_day, so it is a gauge,
    # not a monotonic total: TOTAL would make the statistics engine treat
    # every decrease as a meter reset and sum the running maxima.
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "longest_trip"

    def __init__(self, manager: "TripCountData") -> None:
        """Initialize the longest trip sensor."""
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_longest"

    @property
    def native_value(self) -> StateType:
        """Return the business days of the longest business trip."""
        now = dt_util.now()
        trip = longest_trip(self._manager.data, now, self._manager.trip_judge_hour)
        if trip is None:
            return 0
        return trip_judged_day_count(trip, now, self._manager.trip_judge_hour)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the start and end of the longest business trip."""
        now = dt_util.now()
        trip = longest_trip(self._manager.data, now, self._manager.trip_judge_hour)
        if trip is None:
            return {"start": None, "end": None}
        return {"start": trip.get(TRIP_START), "end": trip.get(TRIP_END)}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up trip_count sensors from a config entry."""
    manager = hass.data[DOMAIN][entry.entry_id]
    now = dt_util.now()
    years = set(days_by_year(manager.data, now, manager.trip_judge_hour))
    years.add(now.year)

    def add_year_sensors(new_years: list[int]) -> None:
        """Add sensors for newly seen years."""
        async_add_entities([TripCountYearSensor(manager, year) for year in new_years])

    manager.set_sensor_add(add_year_sensors)
    manager.mark_sensor_years(years)
    async_add_entities([TripCountYearSensor(manager, year) for year in sorted(years)])
    async_add_entities(
        [
            TripCountMonthSensor(manager),
            TripCountTripsSensor(manager),
            TripCountLongestSensor(manager),
        ]
    )
