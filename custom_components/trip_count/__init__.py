"""Support for counting days and hours away from home."""

import logging
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional, Set

import homeassistant.util.dt as dt_util
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store

from .const import (
    CLEANABLE_RESET_HOURS,
    CONF_AWAY_STATES,
    CONF_BOUNDARY_HOUR,
    CONF_CLEANABLE_RESET,
    CONF_ENTITY_ID,
    DATA_BOUNDARY_HOUR,
    DATA_CLEANABLE,
    DATA_CLEANABLE_UNTIL,
    DEFAULT_AWAY_STATES,
    DEFAULT_BOUNDARY_HOUR,
    DEFAULT_CLEANABLE_RESET,
    DOMAIN,
    PLATFORMS,
    STORAGE_VERSION,
    UPDATE_INTERVAL,
)
from .logic import (
    DATA_AWAY_SINCE,
    DATA_DAILY_HOURS,
    DATA_DAYS,
    DATA_LAST_COUNTED,
    DATA_TRIP_START,
    prune_daily_hours,
    reconcile_days,
    snapshot_hours,
)

_LOGGER = logging.getLogger(__name__)


class TripCountData:
    """Runtime data manager for a trip_count config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the runtime data manager."""
        self.hass = hass
        self.entry = entry
        self.data: Dict[str, Any] = {}
        self.store = Store[Dict[str, Any]](
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.entity_id = ""
        self.away_states: Set[str] = set(DEFAULT_AWAY_STATES)
        self.boundary_hour = DEFAULT_BOUNDARY_HOUR
        self.cleanable_reset = DEFAULT_CLEANABLE_RESET
        self.is_away = False
        self._dirty = False
        self._entities: Set[Any] = set()
        self._sensor_add: Optional[Callable[[List[int]], None]] = None
        self._sensor_years: Set[int] = set()
        self._unsub_state: Optional[Callable[[], None]] = None
        self._unsub_boundary: Optional[Callable[[], None]] = None
        self._unsub_interval: Optional[Callable[[], None]] = None

    async def async_initialize(self) -> None:
        """Load persisted data, catch up and start listening."""
        loaded = await self.store.async_load()
        self.data = loaded if isinstance(loaded, dict) else {}
        self.data.setdefault(DATA_DAYS, {})
        self.data.setdefault(DATA_DAILY_HOURS, {})
        self.data.setdefault(DATA_TRIP_START, None)
        self.data.setdefault(DATA_AWAY_SINCE, None)
        self.data.setdefault(DATA_LAST_COUNTED, None)
        self.data.setdefault(DATA_BOUNDARY_HOUR, DEFAULT_BOUNDARY_HOUR)
        self.data.setdefault(DATA_CLEANABLE, False)
        self.data.setdefault(DATA_CLEANABLE_UNTIL, None)

        options = self.entry.options
        entry_data = self.entry.data
        self.entity_id = options.get(CONF_ENTITY_ID, entry_data.get(CONF_ENTITY_ID, ""))
        self.away_states = set(
            options.get(
                CONF_AWAY_STATES,
                entry_data.get(CONF_AWAY_STATES, DEFAULT_AWAY_STATES),
            )
        )
        self.boundary_hour = int(
            options.get(
                CONF_BOUNDARY_HOUR,
                entry_data.get(CONF_BOUNDARY_HOUR, DEFAULT_BOUNDARY_HOUR),
            )
        )
        self.cleanable_reset = bool(
            options.get(
                CONF_CLEANABLE_RESET,
                entry_data.get(CONF_CLEANABLE_RESET, DEFAULT_CLEANABLE_RESET),
            )
        )
        self.data[DATA_BOUNDARY_HOUR] = self.boundary_hour

        now = dt_util.now()
        state = self.hass.states.get(self.entity_id)
        if state is not None and state.state in self.away_states:
            self.is_away = True
            if not self.data.get(DATA_TRIP_START):
                self.data[DATA_TRIP_START] = now.isoformat()
                self.data[DATA_AWAY_SINCE] = now.isoformat()
                self._dirty = True
            else:
                self._reconcile_and_snapshot(now)
            self._reset_cleanable()

        self._unsub_state = async_track_state_change_event(
            self.hass, [self.entity_id], self._state_changed
        )
        self._unsub_interval = async_track_time_interval(
            self.hass, self._periodic, timedelta(seconds=UPDATE_INTERVAL)
        )
        self._setup_boundary_listener()
        self._maybe_add_year_sensors()
        await self._persist()

    def _reconcile_and_snapshot(self, now: Any) -> None:
        """Catch up on missed boundaries and hours while away."""
        reconcile_days(self.data, now, self.boundary_hour)
        snapshot_hours(self.data, now)
        prune_daily_hours(self.data.setdefault(DATA_DAILY_HOURS, {}), now)
        self._dirty = True

    def _reset_cleanable(self) -> None:
        """Reset the cleanable switch when leaving home."""
        self.data[DATA_CLEANABLE] = False
        self.data[DATA_CLEANABLE_UNTIL] = None
        self._dirty = True

    def _setup_boundary_listener(self) -> None:
        """Register the daily day-boundary callback."""
        if self._unsub_boundary is not None:
            self._unsub_boundary()
        self._unsub_boundary = async_track_time_change(
            self.hass,
            self._boundary_cb,
            hour=self.boundary_hour,
            minute=0,
            second=0,
        )

    @callback
    async def _state_changed(self, event: Any) -> None:
        """Handle a change of the monitored entity state."""
        new_state: Optional[State] = event.data.get("new_state")
        if new_state is None:
            return
        now = dt_util.now()
        is_away = new_state.state in self.away_states
        if is_away and not self.is_away:
            self.data[DATA_TRIP_START] = now.isoformat()
            self.data[DATA_AWAY_SINCE] = now.isoformat()
            self.data[DATA_LAST_COUNTED] = None
            self.is_away = True
            self._reset_cleanable()
            await self._persist()
            self._update_entities()
        elif not is_away and self.is_away:
            self._reconcile_and_snapshot(now)
            self.data[DATA_TRIP_START] = None
            self.data[DATA_AWAY_SINCE] = None
            self.is_away = False
            await self._persist()
            self._update_entities()

    async def _periodic(self, now: Any) -> None:
        """Periodically refresh live values and clean up old data."""
        changed = False
        if self.is_away:
            changed |= reconcile_days(self.data, now, self.boundary_hour) > 0
            changed |= snapshot_hours(self.data, now) > 0
            changed |= prune_daily_hours(
                self.data.setdefault(DATA_DAILY_HOURS, {}), now
            )
        changed |= self._check_cleanable(now)
        if changed:
            self._dirty = True
            await self._persist()
        self._update_entities()
        self._maybe_add_year_sensors()

    async def _boundary_cb(self, now: Any) -> None:
        """Handle the configured day boundary while away."""
        if not self.is_away:
            return
        changed = reconcile_days(self.data, now, self.boundary_hour) > 0
        changed |= snapshot_hours(self.data, now) > 0
        changed |= prune_daily_hours(self.data.setdefault(DATA_DAILY_HOURS, {}), now)
        if changed:
            self._dirty = True
            await self._persist()
        self._update_entities()
        self._maybe_add_year_sensors()

    def _check_cleanable(self, now: Any) -> bool:
        """Auto reset the cleanable switch after the retention period."""
        if not self.cleanable_reset:
            return False
        if not self.data.get(DATA_CLEANABLE):
            return False
        until = self.data.get(DATA_CLEANABLE_UNTIL)
        if not until:
            return False
        parsed = dt_util.parse_datetime(until)
        if parsed is not None and now >= parsed:
            self._set_cleanable_value(False)
            return True
        return False

    def _set_cleanable_value(self, value: bool) -> None:
        """Update the cleanable switch value and its expiry time."""
        self.data[DATA_CLEANABLE] = value
        if value:
            self.data[DATA_CLEANABLE_UNTIL] = (
                dt_util.now() + timedelta(hours=CLEANABLE_RESET_HOURS)
            ).isoformat()
        else:
            self.data[DATA_CLEANABLE_UNTIL] = None

    async def async_set_cleanable(self, value: bool) -> None:
        """Set the cleanable switch value from the switch entity."""
        self._set_cleanable_value(value)
        self._dirty = True
        await self._persist()
        self._update_entities()

    async def async_correct_year(self, year: int, days: int) -> None:
        """Overwrite the recorded day count for a year."""
        self.data.setdefault(DATA_DAYS, {})[str(year)] = days
        self._dirty = True
        await self._persist()
        self._maybe_add_year_sensors()
        self._update_entities()

    async def _persist(self) -> None:
        """Save the runtime data when something changed."""
        if not self._dirty:
            return
        self._dirty = False
        await self.store.async_save(self.data)

    def _update_entities(self) -> None:
        """Schedule a state update for all registered entities."""
        for entity in list(self._entities):
            entity.async_schedule_update_ha_state(force_refresh=True)

    def register_entity(self, entity: Any) -> None:
        """Register an entity for push updates."""
        self._entities.add(entity)

    def unregister_entity(self, entity: Any) -> None:
        """Unregister an entity from push updates."""
        self._entities.discard(entity)

    def set_sensor_add(self, callback_func: Callable[[List[int]], None]) -> None:
        """Set the callback used to add year sensors at runtime."""
        self._sensor_add = callback_func

    def mark_sensor_years(self, years: Set[int]) -> None:
        """Record which year sensors already exist."""
        self._sensor_years.update(years)

    def _maybe_add_year_sensors(self) -> None:
        """Add sensors for years that are not yet present."""
        if self._sensor_add is None:
            return
        existing = set(self._sensor_years)
        new_years = sorted(
            int(year)
            for year in self.data.get(DATA_DAYS, {})
            if int(year) not in existing
        )
        if not new_years:
            return
        self._sensor_years.update(new_years)
        self._sensor_add(new_years)

    @property
    def current_year(self) -> int:
        """Return the current local year."""
        return dt_util.now().year

    async def async_shutdown(self) -> None:
        """Unsubscribe from all listeners and flush pending data."""
        for unsubscribe in (
            self._unsub_state,
            self._unsub_boundary,
            self._unsub_interval,
        ):
            if unsubscribe is not None:
                unsubscribe()
        self._unsub_state = None
        self._unsub_boundary = None
        self._unsub_interval = None
        await self._persist()


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up trip_count from a config entry."""
    manager = TripCountData(hass, entry)
    await manager.async_initialize()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    manager = hass.data[DOMAIN][entry.entry_id]
    await manager.async_shutdown()
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Reload a config entry."""
    await async_unload_entry(hass, entry)
    return await async_setup_entry(hass, entry)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle removal of a config entry."""
    store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    await store.async_remove()
