"""Manager and service-handler level tests for the trip_count integration.

These tests run against a real ``homeassistant`` installation (CI installs
it; on minimal local Pythons without HA they are skipped automatically).
"""

import asyncio
import json
from datetime import date, timedelta

import pytest

pytest.importorskip("homeassistant")

import homeassistant.util.dt as dt_util  # noqa: E402
from custom_components.trip_count import (  # noqa: E402
    DOMAIN,
    SERVICE_DEPART,
    SERVICE_MARK_DAY,
    TripCountData,
    _async_update_listener,
    _register_services,
    async_setup_entry,
)
from custom_components.trip_count.const import CONF_CLEANABLE_RESET  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import ServiceValidationError  # noqa: E402
from homeassistant.helpers.storage import STORAGE_DIR  # noqa: E402


class StubEntry:
    """Duck-typed ConfigEntry covering only the surface TripCountData uses."""

    def __init__(self, entry_id="stub"):
        self.entry_id = entry_id
        self.data = {}
        self.options = {}
        self._on_unload = []

    def async_on_unload(self, func):
        """Match ConfigEntry.async_on_unload(func) -> None."""
        self._on_unload.append(func)

    def add_update_listener(self, listener):
        """Match ConfigEntry.add_update_listener(listener) -> unlisten."""

        def _remove():
            return None

        return _remove


def make_hass(tmp_path):
    """Build a bare HomeAssistant rooted at tmp_path inside a running loop."""
    (tmp_path / STORAGE_DIR).mkdir(exist_ok=True)
    return HomeAssistant(str(tmp_path))


def test_initialize_repairs_naive_storage(tmp_path):
    """A hand-edited naive .storage file is repaired and rewritten aware."""

    async def scenario():
        hass = make_hass(tmp_path)
        store_path = tmp_path / STORAGE_DIR / "trip_count.stub"
        store_path.write_text(
            json.dumps(
                {
                    "key": "trip_count.stub",
                    "version": 2,
                    "minor_version": 1,
                    "data": {
                        "trips": [{"start": "2026-08-25T08:00:00", "end": None}],
                        "cleanable": False,
                        "cleanable_until": None,
                    },
                }
            ),
            encoding="utf-8",
        )
        manager = TripCountData(hass, StubEntry())
        await manager.async_initialize()
        saved = json.loads(store_path.read_text(encoding="utf-8"))
        start = saved["data"]["trips"][0]["start"]
        assert start.startswith("2026-08-25T08:00:00+")
        assert saved["data"]["trips"][0]["end"] is None

    asyncio.run(scenario())


def test_initialize_pairs_timer_with_entry_unload(tmp_path):
    """async_initialize registers the interval unsubscribe on the entry."""

    async def scenario():
        hass = make_hass(tmp_path)
        entry = StubEntry()
        manager = TripCountData(hass, entry)
        await manager.async_initialize()
        assert manager._unsub_interval is not None
        assert manager._unsub_interval in entry._on_unload

    asyncio.run(scenario())


def test_persist_failure_keeps_dirty_and_retries(tmp_path):
    """A failed save keeps the dirty flag so the next change retries."""

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        manager.data = {"trips": [], "cleanable": False, "cleanable_until": None}
        manager._dirty = True
        calls = []

        async def flaky_save(data):
            """Match Store.async_save(data) and fail on the first call."""
            calls.append(data)
            if len(calls) == 1:
                raise OSError("disk full")

        manager.store.async_save = flaky_save
        await manager._persist()
        assert manager._dirty is True
        await manager._persist()
        assert manager._dirty is False
        assert len(calls) == 2

    asyncio.run(scenario())


def test_mark_day_service_and_translation_key(tmp_path):
    """Service handlers register, mutate data and raise keyed errors."""

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        manager.data = {"trips": [], "cleanable": False, "cleanable_until": None}
        _register_services(hass, manager)
        await hass.services.async_call(
            DOMAIN, SERVICE_MARK_DAY, {"date": date(2026, 8, 25)}, blocking=True
        )
        assert manager.data["trips"][0]["start"].startswith("2026-08-25")
        # Same clock as the integration (HA timezone), not the host clock:
        # the two differ across a timezone day boundary.
        tomorrow = dt_util.now().date() + timedelta(days=1)
        with pytest.raises(ServiceValidationError) as exc_info:
            await hass.services.async_call(
                DOMAIN, SERVICE_MARK_DAY, {"date": tomorrow}, blocking=True
            )
        assert exc_info.value.translation_key == "mark_day_future"

    asyncio.run(scenario())


def test_update_listener_reloads_entry(tmp_path):
    """The options update listener routes to a config entry reload."""

    async def scenario():
        hass = make_hass(tmp_path)
        reloaded = []

        class FakeConfigEntries:
            async def async_reload(self, entry_id):
                """Match ConfigEntries.async_reload(entry_id)."""
                reloaded.append(entry_id)

        hass.config_entries = FakeConfigEntries()
        entry = StubEntry()
        await _async_update_listener(hass, entry)
        assert reloaded == [entry.entry_id]

    asyncio.run(scenario())


def test_persist_concurrent_change_not_lost(tmp_path):
    """A change landing during an in-flight save is flushed, not dropped.

    Regression nail for the lost-write window: clearing the dirty flag
    only after the save let a concurrent caller queued on the lock see a
    clean flag and return without ever writing its change.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        manager.data = {"trips": [], "cleanable": False, "cleanable_until": None}
        manager._dirty = True
        saved = []
        in_save = asyncio.Event()
        release = asyncio.Event()

        async def slow_save(data):
            """Match Store.async_save(data); snapshot at entry, then park."""
            snapshot = json.loads(json.dumps(data))
            in_save.set()
            await release.wait()
            saved.append(snapshot)

        manager.store.async_save = slow_save
        first = asyncio.get_running_loop().create_task(manager._persist())
        await in_save.wait()
        # Concurrent caller mutates data, marks dirty, queues on the lock.
        manager.data["trips"].append(
            {"start": "2026-08-25T08:00:00+08:00", "end": None}
        )
        manager._dirty = True
        second = asyncio.get_running_loop().create_task(manager._persist())
        release.set()
        await first
        await second
        assert manager._dirty is False
        assert any(snapshot["trips"] for snapshot in saved)

    asyncio.run(scenario())


def test_setup_registers_update_listener_and_applies_options(tmp_path):
    """Options changes are wired to a reload so they take effect.

    Nail for R1 #6: setup must attach the update listener to the entry;
    deleting that line turns this test red.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        entry = StubEntry()
        listeners = []
        entry.add_update_listener = listeners.append
        reloads = []
        forwarded = []

        class FakeConfigEntries:
            async def async_reload(self, entry_id):
                """Match ConfigEntries.async_reload(entry_id)."""
                reloads.append(entry_id)

            async def async_forward_entry_setups(self, config_entry, platforms):
                """Match ConfigEntries.async_forward_entry_setups(...)."""
                forwarded.append(platforms)

        hass.config_entries = FakeConfigEntries()
        assert await async_setup_entry(hass, entry) is True
        assert len(listeners) == 1
        entry.options = {CONF_CLEANABLE_RESET: False}
        await listeners[0](hass, entry)
        assert reloads == [entry.entry_id]
        assert forwarded
        # A manager built after the reload reads the new option value.
        manager = TripCountData(hass, entry)
        await manager.async_initialize()
        assert manager.cleanable_reset is False

    asyncio.run(scenario())


def test_setup_retry_after_forward_failure_stops_stale_manager(tmp_path):
    """A setup retry shuts the stale manager down instead of leaking it.

    Nail for R1 #7: without the stale guard the first manager's timer and
    store keep running alongside the new one (double timer, stale writes).
    """

    async def scenario():
        hass = make_hass(tmp_path)
        entry = StubEntry()
        attempts = {"count": 0}

        class FlakyConfigEntries:
            async def async_forward_entry_setups(self, config_entry, platforms):
                """Match ConfigEntries.async_forward_entry_setups(...)."""
                attempts["count"] += 1
                if attempts["count"] == 1:
                    raise RuntimeError("platform forwarding boom")

        hass.config_entries = FlakyConfigEntries()
        with pytest.raises(RuntimeError):
            await async_setup_entry(hass, entry)
        stale = hass.data[DOMAIN][entry.entry_id]
        shutdown_calls = []
        original_shutdown = stale.async_shutdown

        async def spy_shutdown():
            shutdown_calls.append(1)
            await original_shutdown()

        stale.async_shutdown = spy_shutdown
        assert await async_setup_entry(hass, entry) is True
        assert shutdown_calls == [1]
        assert hass.data[DOMAIN][entry.entry_id] is not stale
        # On_unload callbacks (run by HA core on failed setup/unload) must
        # remove the registered services.
        for func in entry._on_unload:
            func()
        assert not hass.services.has_service(DOMAIN, SERVICE_DEPART)

    asyncio.run(scenario())
