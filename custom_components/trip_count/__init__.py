"""Support for tracking business trip segments."""

import asyncio
import logging
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import voluptuous as vol

import homeassistant.util.dt as dt_util
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from . import web as web_mod
from .const import (
    CLEANABLE_RESET_HOURS,
    CONF_CLEANABLE_RESET,
    CONF_TRIP_JUDGE_HOUR,
    DATA_CLEANABLE,
    DATA_CLEANABLE_UNTIL,
    DEFAULT_CLEANABLE_RESET,
    DEFAULT_TRIP_JUDGE_HOUR,
    DOMAIN,
    PLATFORMS,
    SERVICE_ATTR_DATE,
    SERVICE_BACK,
    SERVICE_DEPART,
    SERVICE_MARK_DAY,
    SERVICE_UNDO_DAY,
    STORAGE_VERSION,
    UPDATE_INTERVAL,
)
from .logic import (
    FutureDayError,
    OpenTripDayError,
    close_open_trip,
    days_by_year,
    mark_day,
    normalize_trips,
    start_open_trip,
    undo_day,
)

_LOGGER = logging.getLogger(__name__)


class _TripCountStore(Store[dict[str, Any]]):
    """Store with an explicit no-migration policy.

    This integration debuted at STORAGE_VERSION 2 and has no migration
    path. An on-disk major version that differs (older or newer) is
    refused loudly with a warning instead of being silently replaced by
    an empty payload; minor-only differences keep the stored data.
    """

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Refuse major-version mismatches (no-migration policy).

        HA core (2026.1 storage.py) re-raises NotImplementedError when
        the stored major version differs, so setup fails loudly and the
        on-disk file is never overwritten by a fresh empty payload.
        """
        if old_major_version == self.version:
            # Same format, only the minor version drifted: keep the data.
            return old_data
        _LOGGER.warning(
            "trip_count: storage version %s.%s does not match the expected "
            "%s.%s and no migration path exists (this integration started "
            "at version 2); refusing to load %s. Restore it from a backup "
            "or edit it manually before restarting.",
            old_major_version,
            old_minor_version,
            self.version,
            self.minor_version,
            self.key,
        )
        raise NotImplementedError


def _read_judge_hour(entry: ConfigEntry) -> int:
    """Read the trip decision point from options with loud repair (F-586).

    Hand-edited options are untrusted input: a non-int warns and falls
    back to the default, an out-of-range int clamps — the SAME reader
    backs the options-form default, so a bad stored value can always be
    fixed through the UI instead of bricking the form with a ValueError.
    """
    raw = entry.options.get(
        CONF_TRIP_JUDGE_HOUR,
        entry.data.get(CONF_TRIP_JUDGE_HOUR, DEFAULT_TRIP_JUDGE_HOUR),
    )
    try:
        hour = int(raw)
    except (TypeError, ValueError):
        _LOGGER.warning(
            "trip_count: invalid trip_judge_hour %r, using default %s",
            raw,
            DEFAULT_TRIP_JUDGE_HOUR,
        )
        hour = DEFAULT_TRIP_JUDGE_HOUR
    if not 0 <= hour <= 23:
        _LOGGER.warning(
            "trip_count: trip_judge_hour %s outside 0-23, clamping",
            hour,
        )
        return min(max(hour, 0), 23)
    return hour


def _read_cleanable_reset(entry: ConfigEntry) -> bool:
    """Read the cleanable auto-reset flag; non-bool warns and falls back.

    bool("false") is True — a hand-edited string must not silently flip
    the switch semantics (F-586).
    """
    raw = entry.options.get(
        CONF_CLEANABLE_RESET,
        entry.data.get(CONF_CLEANABLE_RESET, DEFAULT_CLEANABLE_RESET),
    )
    if isinstance(raw, bool):
        return raw
    _LOGGER.warning(
        "trip_count: invalid cleanable_reset %r, using default %s",
        raw,
        DEFAULT_CLEANABLE_RESET,
    )
    return DEFAULT_CLEANABLE_RESET


class TripCountData:
    """Runtime data manager for a trip_count config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the runtime data manager."""
        self.hass = hass
        self.entry = entry
        self.data: dict[str, Any] = {}
        self.store = _TripCountStore(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.cleanable_reset = DEFAULT_CLEANABLE_RESET
        # Business-trip decision point hour. Initialized here, reassured
        # from options in async_initialize, consumed by the derivation
        # functions the sensors, the payload and the year-sensor adder call.
        self.trip_judge_hour = DEFAULT_TRIP_JUDGE_HOUR
        self._dirty = False
        # Serializes _persist callers (services, periodic tick, shutdown).
        self._persist_lock = asyncio.Lock()
        # Last cleanable_until value already warned about (sentinel object:
        # nothing warned yet, so even a missing value warns once). Used by
        # _check_cleanable to keep bad values at one warning per value
        # instead of repeating every UPDATE_INTERVAL tick (trip-viz-124
        # R2 #6).
        self._cleanable_warned: object = object()
        self._entities: set[Any] = set()
        self._sensor_add: Callable[[list[int]], None] | None = None
        self._sensor_years: set[int] = set()
        self._unsub_interval: Callable[[], None] | None = None

    async def async_initialize(self) -> None:
        """Load persisted data, repair bad segments and start listeners."""
        # A major-version mismatch raises NotImplementedError from
        # _TripCountStore._async_migrate_func (no-migration policy), so
        # setup fails loudly before anything can overwrite the file.
        loaded = await self.store.async_load()
        if loaded is None:
            # Missing file, an empty file, or a corrupt file that HA core
            # already quarantined as *.corrupt with an ERROR log and a
            # repairs issue.
            self.data = {}
        elif not isinstance(loaded, dict):
            _LOGGER.warning(
                "trip_count: stored payload is %s, resetting to empty",
                type(loaded).__name__,
            )
            self.data = {}
        else:
            self.data = loaded
        # Single defense point for bad stored segments (drops, merges and
        # clamps happen inside normalize_trips, which logs every repair).
        if normalize_trips(self.data, dt_util.now()):
            self._dirty = True
        self.data.setdefault(DATA_CLEANABLE, False)
        self.data.setdefault(DATA_CLEANABLE_UNTIL, None)
        # Shared readers apply the untrusted-input policy (warn + repair)
        # to BOTH the runtime and the options-form defaults (F-586), so a
        # hand-edited bad value can always be fixed through the UI.
        self.trip_judge_hour = _read_judge_hour(self.entry)
        self.cleanable_reset = _read_cleanable_reset(self.entry)
        self._unsub_interval = async_track_time_interval(
            self.hass, self._periodic, timedelta(seconds=UPDATE_INTERVAL)
        )
        # Pair the timer with the entry lifecycle: HA core runs on_unload
        # callbacks both on unload and on a failed setup. Cancelling the
        # interval twice is safe (async_shutdown also clears the attribute).
        self.entry.async_on_unload(self._unsub_interval)
        self._maybe_add_year_sensors()
        await self._persist()

    async def _periodic(self, now: Any) -> None:
        """Periodically expire the cleanable switch and refresh entities."""
        if self._check_cleanable(now):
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
            # R2 #6: a missing until is the same kind of bad value as an
            # unparseable one — the auto reset is disabled either way, so
            # warn (once per value) instead of silently stranding the
            # switch ON forever.
            if self._cleanable_warned != until:
                self._cleanable_warned = until
                _LOGGER.warning(
                    "trip_count: cleanable_until missing while cleanable is "
                    "on, auto reset disabled"
                )
            return False
        parsed = dt_util.parse_datetime(until)
        if parsed is None:
            if self._cleanable_warned != until:
                self._cleanable_warned = until
                _LOGGER.warning(
                    "trip_count: unparseable cleanable_until %r, auto reset disabled",
                    until,
                )
            return False
        if parsed.tzinfo is None:
            # parse_datetime keeps naive input naive; attach the configured
            # timezone so the comparison below cannot raise TypeError.
            # VM-verified (trip-viz-124 R2 #6): dt_util.as_local attaches
            # DEFAULT_TIME_ZONE to naive values BEFORE any astimezone
            # conversion (dt.py as_local branches on tzinfo is None), so
            # the wall time is kept and the SYSTEM timezone never leaks
            # into the comparison — the R2 report's system-zone premise
            # does not hold on HA 2026.1.3, and as_local stays.
            if self._cleanable_warned != until:
                self._cleanable_warned = until
                _LOGGER.warning(
                    "trip_count: naive cleanable_until %r, assuming local timezone",
                    until,
                )
            parsed = dt_util.as_local(parsed)
        if now >= parsed:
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

    def _reset_cleanable(self) -> None:
        """Reset the cleanable switch when a trip starts."""
        self.data[DATA_CLEANABLE] = False
        self.data[DATA_CLEANABLE_UNTIL] = None
        self._dirty = True

    async def async_depart(self) -> None:
        """Open a trip segment (depart button or trip_count.depart)."""
        if not start_open_trip(self.data, dt_util.now()):
            _LOGGER.warning("trip_count: depart ignored, a trip is already open")
            return
        self._reset_cleanable()
        self._dirty = True
        await self._persist()
        self._update_entities()

    async def async_back(self) -> None:
        """Close the open trip segment (back button or trip_count.back)."""
        if not close_open_trip(self.data, dt_util.now()):
            _LOGGER.warning("trip_count: back ignored, no trip is open")
            return
        self._dirty = True
        await self._persist()
        self._update_entities()

    async def async_mark_day(self, day: date) -> None:
        """Mark a calendar day as away."""
        try:
            changed = mark_day(self.data, day, dt_util.now())
        except FutureDayError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="mark_day_future"
            ) from err
        if changed:
            self._dirty = True
            await self._persist()
            self._update_entities()
        else:
            # Symmetric with undo_day's no-op warning: the service call
            # "succeeds" either way, so this log is the only trace.
            _LOGGER.info("trip_count: mark_day %s already marked, no change", day)

    async def async_undo_day(self, day: date) -> None:
        """Remove the away mark for a calendar day."""
        try:
            changed = undo_day(self.data, day, dt_util.now())
        except FutureDayError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="undo_day_future"
            ) from err
        except OpenTripDayError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="undo_day_in_open_trip"
            ) from err
        if changed:
            self._dirty = True
            await self._persist()
            self._update_entities()
        else:
            _LOGGER.warning("trip_count: undo_day %s matched no marked day", day)

    async def _persist(self) -> None:
        """Save the runtime data when something changed."""
        if not self._dirty:
            return
        async with self._persist_lock:
            # Clear before saving: a change landing while the save is in
            # flight re-sets the flag and the loop flushes it too. The old
            # clear-after-save shape dropped such changes (the queued caller
            # saw a clean flag and returned without writing).
            while self._dirty:
                self._dirty = False
                try:
                    await self.store.async_save(self.data)
                except asyncio.CancelledError:
                    # A cancelled save (shutdown/reload) must restore the
                    # flag: the change is still unsaved. CancelledError is
                    # a BaseException subclass, so the branch below cannot
                    # catch it.
                    self._dirty = True
                    raise
                except Exception:
                    # Keep the dirty flag so the next change retries instead
                    # of silently losing this version.
                    self._dirty = True
                    _LOGGER.exception("trip_count: failed to persist data")
                    return

    def _update_entities(self) -> None:
        """Push current values to all registered entities."""
        for entity in list(self._entities):
            entity.async_write_ha_state()

    def register_entity(self, entity: Any) -> None:
        """Register an entity for push updates."""
        self._entities.add(entity)

    def unregister_entity(self, entity: Any) -> None:
        """Unregister an entity from push updates."""
        self._entities.discard(entity)

    def set_sensor_add(self, callback_func: Callable[[list[int]], None]) -> None:
        """Set the callback used to add year sensors at runtime."""
        self._sensor_add = callback_func

    def mark_sensor_years(self, years: set[int]) -> None:
        """Record which year sensors already exist.

        Paired with _maybe_add_year_sensors: initialized by sensor.py setup,
        used by the periodic listener to add sensors for newly seen years.
        """
        self._sensor_years.update(years)

    def _maybe_add_year_sensors(self) -> None:
        """Add sensors for years that are not yet present."""
        if self._sensor_add is None:
            return
        now = dt_util.now()
        years = set(days_by_year(self.data, now, self.trip_judge_hour))
        years.add(now.year)
        new_years = sorted(year for year in years if year not in self._sensor_years)
        if not new_years:
            return
        self._sensor_years.update(new_years)
        self._sensor_add(new_years)

    async def async_shutdown(self) -> None:
        """Unsubscribe from listeners and flush pending data."""
        if self._unsub_interval is not None:
            self._unsub_interval()
            self._unsub_interval = None
        await self._persist()


@callback
def _register_services(hass: HomeAssistant, manager: TripCountData) -> None:
    """Register the trip_count services (removed again on unload)."""

    async def handle_depart(call: ServiceCall) -> None:
        """Handle a trip_count.depart call."""
        await manager.async_depart()

    async def handle_back(call: ServiceCall) -> None:
        """Handle a trip_count.back call."""
        await manager.async_back()

    async def handle_mark_day(call: ServiceCall) -> None:
        """Handle a trip_count.mark_day call."""
        await manager.async_mark_day(call.data[SERVICE_ATTR_DATE])

    async def handle_undo_day(call: ServiceCall) -> None:
        """Handle a trip_count.undo_day call."""
        await manager.async_undo_day(call.data[SERVICE_ATTR_DATE])

    hass.services.async_register(DOMAIN, SERVICE_DEPART, handle_depart)
    hass.services.async_register(DOMAIN, SERVICE_BACK, handle_back)
    hass.services.async_register(
        DOMAIN,
        SERVICE_MARK_DAY,
        handle_mark_day,
        schema=vol.Schema({vol.Required(SERVICE_ATTR_DATE): cv.date}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_UNDO_DAY,
        handle_undo_day,
        schema=vol.Schema({vol.Required(SERVICE_ATTR_DATE): cv.date}),
    )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when it is updated so new options take effect."""
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _async_teardown_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove services and runtime data (paired with _register_services).

    Registered on the entry in async_setup_entry: HA core runs on_unload
    callbacks on a normal unload and on a failed setup, so services and the
    hass.data slot never leak across a setup retry.
    """
    for service in (
        SERVICE_DEPART,
        SERVICE_BACK,
        SERVICE_MARK_DAY,
        SERVICE_UNDO_DAY,
    ):
        hass.services.async_remove(DOMAIN, service)
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if not hass.data.get(DOMAIN):
        # Last entry gone: unregister the hub page (views/static paths
        # stay for the rest of the HA run, guarded by web.py flags).
        web_mod.async_unload_web(hass)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up trip_count from a config entry."""
    # A retry after a platform failure re-runs setup without an unload in
    # between; shut the stale manager down first so its timer cannot keep
    # writing stale snapshots to .storage alongside the new one.
    stale = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if stale is not None:
        await stale.async_shutdown()
    manager = TripCountData(hass, entry)
    await manager.async_initialize()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = manager
    _register_services(hass, manager)
    entry.async_on_unload(lambda: _async_teardown_entry(hass, entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Options are only read at setup time; reload on updates so a changed
    # cleanable_reset takes effect without a restart. async_on_unload removes
    # the listener again, so repeated setups cannot stack duplicate listeners.
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    # REST views + static assets + FumihaHub shell page (idempotent per
    # HA run via web.py flags; teardown in _async_teardown_entry).
    await web_mod.async_setup_web(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry (services and hass.data are cleaned by on_unload)."""
    manager = hass.data[DOMAIN][entry.entry_id]
    # Unload the platforms first: when that fails HA keeps the entry
    # LOADED (on_unload does not run), and shutting the manager down
    # beforehand would leave a half-alive entry whose periodic refresh
    # never runs again until a reload or restart.
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await manager.async_shutdown()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle removal of a config entry."""
    store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    await store.async_remove()
