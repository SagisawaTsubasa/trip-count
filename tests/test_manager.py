"""Manager and service-handler level tests for the trip_count integration.

These tests run against a real ``homeassistant`` installation (CI installs
it; on minimal local Pythons without HA they are skipped automatically).
"""

import asyncio
import json
import logging
from datetime import date, timedelta

import pytest

pytest.importorskip("homeassistant")

from zoneinfo import ZoneInfo  # noqa: E402

import homeassistant.util.dt as dt_util  # noqa: E402


def _marker_defaults(schema) -> dict:
    """Read marker defaults in a voluptuous-0.14/0.16 compatible way.

    voluptuous 0.16 stores ``default`` via ``default_factory``: even a
    plain value is wrapped as ``lambda: value``, so reading ``key.default``
    raw yields a callable. Calling callables normalizes both versions.
    """
    return {
        key.schema: (key.default() if callable(key.default) else key.default)
        for key in schema.schema
    }


from custom_components.trip_count import (  # noqa: E402
    DOMAIN,
    SERVICE_DEPART,
    SERVICE_MARK_DAY,
    TripCountData,
    _async_update_listener,
    _register_services,
    async_setup_entry,
    async_unload_entry,
)
from custom_components.trip_count.config_flow import (  # noqa: E402
    TripCountOptionsFlow,
)
from custom_components.trip_count.const import (  # noqa: E402
    CONF_CLEANABLE_RESET,
    CONF_TRIP_JUDGE_HOUR,
    DEFAULT_TRIP_JUDGE_HOUR,
)
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.data_entry_flow import FlowResultType  # noqa: E402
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
    hass = HomeAssistant(str(tmp_path))

    # Pin the decision-point timezone: judge-hour semantics are defined
    # against "local wall clock", and the +08:00 fixtures only judge
    # identically when now() is +08:00. CI runners are UTC and would
    # otherwise judge the same fixture differently from the VM gate.
    dt_util.set_default_time_zone(ZoneInfo("Asia/Shanghai"))

    # A bare HomeAssistant has no http component (hass.http is None);
    # async_setup_entry registers the web layer, so record what it asks
    # the (absent) http app to do instead of letting it crash on None.
    # No router stub (trip-viz-124 R3 #3): the R2 stub invented a fake
    # resources()/canonical surface instead of using real aiohttp objects,
    # so no gate ever exercised web.py's assumptions against the real
    # router. web.py static bookkeeping is flags-based and never touches
    # app.router, so the stub only records views and static configs.
    class _StubHttp:
        def __init__(self) -> None:
            self.views = []
            self.static_configs = []

        def register_view(self, view) -> None:
            """Match http.register_view(view)."""
            self.views.append(view)

        async def async_register_static_paths(self, configs) -> None:
            """Match http.async_register_static_paths(configs)."""
            self.static_configs.extend(configs)

    hass.http = _StubHttp()
    return hass
    return hass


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


def test_initialize_rejects_older_storage_version(tmp_path, caplog):
    """An on-disk v1 payload fails setup loudly and is never overwritten.

    Nail for R3 #1: this integration started at STORAGE_VERSION 2 with
    no migration path. HA core re-raises NotImplementedError from the
    migrate hook on a major mismatch (2026.1 storage.py), so the legacy
    file must survive on disk instead of being replaced by an empty v2.
    The warning (not a silent bare raise) points the user at the file.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        store_path = tmp_path / STORAGE_DIR / "trip_count.stub"
        store_path.write_text(
            json.dumps(
                {
                    "key": "trip_count.stub",
                    "version": 1,
                    "minor_version": 1,
                    "data": {
                        "trips": [{"start": "2026-08-25T08:00:00+08:00", "end": None}],
                        "cleanable": False,
                        "cleanable_until": None,
                    },
                }
            ),
            encoding="utf-8",
        )
        manager = TripCountData(hass, StubEntry())
        with pytest.raises(NotImplementedError), caplog.at_level(logging.WARNING):
            await manager.async_initialize()
        assert "no migration path" in caplog.text
        # The refused v1 payload must still be on disk verbatim.
        assert json.loads(store_path.read_text(encoding="utf-8"))["version"] == 1

    asyncio.run(scenario())


def test_persist_cancellation_keeps_dirty(tmp_path):
    """A cancelled save must restore the dirty flag.

    Nail for R3 #2: CancelledError is a BaseException subclass and used
    to slip past the except-Exception branch, silently dropping the
    unsaved change on a shutdown or reload cancel.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        manager.data = {"trips": [], "cleanable": False, "cleanable_until": None}
        manager._dirty = True
        in_save = asyncio.Event()

        async def parked_save(data):
            """Match Store.async_save(data); park until cancelled."""
            in_save.set()
            await asyncio.Event().wait()

        manager.store.async_save = parked_save
        task = asyncio.get_running_loop().create_task(manager._persist())
        await in_save.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert manager._dirty is True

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
    clean flag and return without ever writing its change. Also nails
    the serialisation itself: saves never overlap (max_active == 1).
    """

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        manager.data = {"trips": [], "cleanable": False, "cleanable_until": None}
        manager._dirty = True
        saved = []
        in_save = asyncio.Event()
        release = asyncio.Event()
        active = 0
        max_active = 0

        async def slow_save(data):
            """Match Store.async_save(data); snapshot at entry, then park."""
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            snapshot = json.loads(json.dumps(data))
            in_save.set()
            await release.wait()
            saved.append(snapshot)
            active -= 1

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
        # Lock nail (R3 #3): without _persist_lock the queued caller
        # enters slow_save while the first is parked and max_active
        # becomes 2; with the lock the holder flushes both changes and
        # saves never overlap.
        assert max_active == 1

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


def test_shutdown_flushes_pending_data_and_cancels_timer(tmp_path):
    """async_shutdown cancels the interval timer and flushes dirty data.

    Nail for R3 #4: shutdown has two load-bearing side effects beyond
    being called at all — the timer must stop and pending changes must
    reach the store before the manager goes away.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        manager.data = {
            "trips": [{"start": "2026-08-25T08:00:00+08:00", "end": None}],
            "cleanable": False,
            "cleanable_until": None,
        }
        manager._dirty = True
        unsub_calls = []

        def spy_unsub():
            unsub_calls.append(1)

        manager._unsub_interval = spy_unsub
        saved = []

        async def fake_save(data):
            """Match Store.async_save(data)."""
            saved.append(json.loads(json.dumps(data)))

        manager.store.async_save = fake_save
        await manager.async_shutdown()
        assert unsub_calls == [1]
        assert manager._unsub_interval is None
        assert manager._dirty is False
        assert any(snapshot["trips"] for snapshot in saved)

    asyncio.run(scenario())


def test_unload_platforms_before_shutdown(tmp_path):
    """A failed platform unload must not kill the manager timer.

    Nail for R3 #9: HA keeps the entry LOADED when async_unload_platforms
    returns False, so shutting the manager down first would leave a
    half-alive entry (timer dead, no periodic refresh) until a reload.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        entry = StubEntry()
        manager = TripCountData(hass, StubEntry())
        hass.data[DOMAIN] = {entry.entry_id: manager}
        shutdown_calls = []

        async def spy_shutdown():
            shutdown_calls.append(1)

        manager.async_shutdown = spy_shutdown
        results = [False, True]

        class FlakyConfigEntries:
            async def async_unload_platforms(self, config_entry, platforms):
                """Match ConfigEntries.async_unload_platforms(...)."""
                return results.pop(0)

        hass.config_entries = FlakyConfigEntries()
        assert await async_unload_entry(hass, entry) is False
        assert shutdown_calls == []
        assert await async_unload_entry(hass, entry) is True
        assert shutdown_calls == [1]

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


def test_platform_modules_import_and_translation_keys_exist():
    """Every platform module imports against real HA; keys match the JSONs.

    Nail for R4 #2 (F-509): no test ever imported the platform modules,
    so a broken import symbol or an entity key dropped from strings and
    both translations kept the whole suite green.
    """
    from pathlib import Path
    from types import SimpleNamespace

    from custom_components.trip_count import (
        binary_sensor as bs_mod,
    )
    from custom_components.trip_count import (
        button as btn_mod,
    )
    from custom_components.trip_count import (
        config_flow as cfg_mod,
    )
    from custom_components.trip_count import (
        entity as ent_mod,
    )
    from custom_components.trip_count import (
        sensor as sensor_mod,
    )
    from custom_components.trip_count import (
        switch as switch_mod,
    )

    pkg_dir = Path(__file__).resolve().parents[1] / "custom_components" / "trip_count"
    # F-621: web.py registers HomeAssistantView on hass.http at setup;
    # core.py defaults hass.http to None and bootstrap only assigns it
    # when the http component loads, so a minimal HA (no default_config)
    # needs the declared dependency or the whole entry setup dies.
    manifest = json.loads((pkg_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "trip_count"
    assert "http" in manifest.get("dependencies", [])
    trees = {
        name: json.loads((pkg_dir / rel).read_text(encoding="utf-8"))
        for name, rel in (
            ("strings", "strings.json"),
            ("en", "translations/en.json"),
            ("zh-Hans", "translations/zh-Hans.json"),
        )
    }
    fake_manager = SimpleNamespace(entry=StubEntry())
    entities = [
        ("sensor", sensor_mod.TripCountYearSensor(fake_manager, 2026)),
        ("sensor", sensor_mod.TripCountMonthSensor(fake_manager)),
        ("sensor", sensor_mod.TripCountTripsSensor(fake_manager)),
        ("sensor", sensor_mod.TripCountLongestSensor(fake_manager)),
        ("binary_sensor", bs_mod.TripCountTripBinarySensor(fake_manager)),
        ("button", btn_mod.TripCountDepartButton(fake_manager)),
        ("button", btn_mod.TripCountBackButton(fake_manager)),
        ("switch", switch_mod.TripCountCleanableSwitch(fake_manager)),
    ]
    for name, tree in trees.items():
        for platform, entity in entities:
            # HA's CachedProperties metaclass moves the class-body
            # ``_attr_translation_key`` string to ``__attr_translation_key``
            # and installs a property in its place, so the value is only
            # reachable per instance through the public translation_key
            # (the same surface HA itself uses to render entity names).
            assert entity.translation_key in tree["entity"][platform], (
                name,
                type(entity).__name__,
            )
    # config_flow and the shared entity base import against real HA too.
    assert cfg_mod.TripCountConfigFlow is not None
    assert ent_mod.TripCountEntity is not None


def test_check_cleanable_auto_resets_after_expiry(tmp_path):
    """The cleanable switch auto resets once cleanable_until has passed.

    Nail for R4 #4 (F-511): _check_cleanable had zero coverage, so the
    48h auto reset could be deleted silently.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        await manager.async_initialize()
        manager._set_cleanable_value(True)
        # Not expired yet: now is inside the 48h window.
        assert manager._check_cleanable(dt_util.now()) is False
        assert manager.data["cleanable"] is True
        manager.data["cleanable_until"] = (
            dt_util.now() - timedelta(hours=1)
        ).isoformat()
        assert manager._check_cleanable(dt_util.now()) is True
        assert manager.data["cleanable"] is False
        assert manager.data["cleanable_until"] is None

    asyncio.run(scenario())


def test_check_cleanable_option_off_never_resets(tmp_path):
    """cleanable_reset=False disables the auto reset entirely."""

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        await manager.async_initialize()
        manager.cleanable_reset = False
        manager._set_cleanable_value(True)
        manager.data["cleanable_until"] = (
            dt_util.now() - timedelta(hours=1)
        ).isoformat()
        assert manager._check_cleanable(dt_util.now()) is False
        assert manager.data["cleanable"] is True

    asyncio.run(scenario())


def test_check_cleanable_unparseable_until_warns_no_reset(tmp_path, caplog):
    """An unparseable cleanable_until warns and never resets (loud, no
    silent fallthrough that would strand the switch ON forever)."""

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        await manager.async_initialize()
        manager._set_cleanable_value(True)
        manager.data["cleanable_until"] = "not-a-date"
        with caplog.at_level(logging.WARNING):
            assert manager._check_cleanable(dt_util.now()) is False
        assert "unparseable cleanable_until" in caplog.text
        assert manager.data["cleanable"] is True

    asyncio.run(scenario())


def test_depart_resets_cleanable_switch(tmp_path):
    """Starting a trip resets the cleanable switch and its expiry."""

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        await manager.async_initialize()
        manager._set_cleanable_value(True)
        await manager.async_depart()
        assert manager.data["cleanable"] is False
        assert manager.data["cleanable_until"] is None
        assert len(manager.data["trips"]) == 1
        assert manager.data["trips"][0]["end"] is None

    asyncio.run(scenario())


def test_maybe_add_year_sensors_adds_each_year_once(tmp_path):
    """New years are added exactly once, not on every periodic tick."""

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        await manager.async_initialize()
        manager.data["trips"] = [
            {"start": "2024-06-01T08:00:00+00:00", "end": "2024-06-03T18:00:00+00:00"}
        ]
        added = []
        manager.set_sensor_add(added.extend)
        manager._maybe_add_year_sensors()
        assert sorted(added) == [2024, dt_util.now().year]
        added.clear()
        manager._maybe_add_year_sensors()
        assert added == []

    asyncio.run(scenario())


def test_remove_entry_deletes_store_file(tmp_path):
    """async_remove_entry removes the .storage file (no orphan left)."""

    async def scenario():
        from custom_components.trip_count import async_remove_entry

        hass = make_hass(tmp_path)
        entry = StubEntry()
        manager = TripCountData(hass, entry)
        await manager.async_initialize()
        store_path = tmp_path / STORAGE_DIR / "trip_count.stub"
        assert store_path.exists()
        await async_remove_entry(hass, entry)
        assert not store_path.exists()

    asyncio.run(scenario())


def test_static_registration_records_done_prefixes(tmp_path):
    """web.py keeps an exact per-prefix ledger in flags["static_done"].

    Nail for trip-viz-124 R3 #1 (half-registration window): each
    StaticPathConfig registers in its own all-or-nothing call and the
    flags set is the only bookkeeping — no router introspection, so the
    behavior cannot drift from aiohttp's resource shape (VM probe: a
    real StaticResource's canonical equals the prefix, so the R2
    introspection happened to work, but coupling the ledger to it still
    required a stub inventing the surface — R3 #3). A retry after a
    partial failure registers exactly the missing prefix.
    """

    async def scenario():
        from custom_components.trip_count import web as web_mod

        hass = make_hass(tmp_path)
        stub = hass.http
        await web_mod.async_setup_web(hass)
        first = [config.url_path for config in stub.static_configs]
        assert first == ["/trip_count", "/trip_count/www"], first
        flags = hass.data[web_mod.WEB_DATA_KEY]
        assert flags["static_done"] == {"/trip_count", "/trip_count/www"}

        # Retry with the ledger intact (entry reload): nothing re-registered.
        await web_mod.async_setup_web(hass)
        assert [config.url_path for config in stub.static_configs] == first

        # Partial window: only /trip_count got recorded before the second
        # call failed; the retry registers exactly the missing prefix.
        flags["static_done"] = {"/trip_count"}
        stub.static_configs.clear()
        await web_mod.async_setup_web(hass)
        assert [config.url_path for config in stub.static_configs] == [
            "/trip_count/www"
        ], stub.static_configs

    asyncio.run(scenario())


def test_check_cleanable_missing_until_warns_once(tmp_path, caplog):
    """cleanable=on with a missing until warns once, never resets.

    Nail for R2 #6: the missing-until branch used to be silent while the
    neighboring unparseable branch warned — the auto reset was disabled
    forever with no trace. Bad values warn once per value; the periodic
    tick must not repeat the same warning every UPDATE_INTERVAL.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        await manager.async_initialize()
        manager._set_cleanable_value(True)
        manager.data["cleanable_until"] = None
        with caplog.at_level(logging.WARNING):
            assert manager._check_cleanable(dt_util.now()) is False
            assert manager._check_cleanable(dt_util.now()) is False
        assert "cleanable_until missing" in caplog.text
        assert caplog.text.count("cleanable_until missing") == 1
        assert manager.data["cleanable"] is True

    asyncio.run(scenario())


def test_check_cleanable_bad_value_warns_once_per_value(tmp_path, caplog):
    """An unparseable until warns once; a changed value warns again.

    Nail for R2 #6 (dedupe by value): identical bad values are warned
    once, a new value must warn again so a fresh corruption is visible.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        manager = TripCountData(hass, StubEntry())
        await manager.async_initialize()
        manager._set_cleanable_value(True)
        manager.data["cleanable_until"] = "not-a-date"
        with caplog.at_level(logging.WARNING):
            for _ in range(3):
                assert manager._check_cleanable(dt_util.now()) is False
        assert caplog.text.count("unparseable cleanable_until") == 1
        manager.data["cleanable_until"] = "also-bad"
        assert manager._check_cleanable(dt_util.now()) is False
        assert caplog.text.count("unparseable cleanable_until") == 2

    asyncio.run(scenario())


def test_options_flow_mirror_judge_hour(tmp_path):
    """Options GET defaults and POST write-back mirror BOTH fields (R3).

    The decision point must survive a save: the schema default reads the
    stored option first (GET mirror), and the POST result carries both
    fields whole — saving once cannot silently drop the other option or
    reset the judge hour to the default.
    """

    async def scenario():
        hass = make_hass(tmp_path)
        entry = StubEntry()
        entry.options = {CONF_TRIP_JUDGE_HOUR: 9}

        class FakeConfigEntries:
            def async_get_known_entry(self, entry_id):
                """Match ConfigEntries.async_get_known_entry(entry_id)."""
                return entry

        hass.config_entries = FakeConfigEntries()
        flow = TripCountOptionsFlow()
        flow.hass = hass
        flow.handler = entry.entry_id

        # GET mirror: the shown default is the stored option, not 4.
        shown = await flow.async_step_init(None)
        defaults = _marker_defaults(shown["data_schema"])
        assert defaults[CONF_TRIP_JUDGE_HOUR] == 9
        assert defaults[CONF_CLEANABLE_RESET] is True

        # POST write-back: both fields travel whole, nothing is popped.
        result = await flow.async_step_init(
            {CONF_CLEANABLE_RESET: False, CONF_TRIP_JUDGE_HOUR: 9}
        )
        assert result["type"] == FlowResultType.CREATE_ENTRY
        assert result["data"] == {
            CONF_CLEANABLE_RESET: False,
            CONF_TRIP_JUDGE_HOUR: 9,
        }

    asyncio.run(scenario())


def test_initialize_reads_judge_hour_options(tmp_path, caplog):
    """The decision point loads options→data→default; bad values warn.

    Hand-edited options are untrusted input: a non-int falls back to the
    default and an out-of-range int clamps — both with a WARNING, never
    a silent fallback (错误必须响).
    """

    async def scenario():
        hass = make_hass(tmp_path)
        entry = StubEntry()
        entry.options = {CONF_TRIP_JUDGE_HOUR: 9}
        manager = TripCountData(hass, entry)
        await manager.async_initialize()
        assert manager.trip_judge_hour == 9

        entry2 = StubEntry(entry_id="stub2")
        entry2.data = {CONF_TRIP_JUDGE_HOUR: 7}
        manager2 = TripCountData(hass, entry2)
        await manager2.async_initialize()
        assert manager2.trip_judge_hour == 7

        entry3 = StubEntry(entry_id="stub3")
        manager3 = TripCountData(hass, entry3)
        await manager3.async_initialize()
        assert manager3.trip_judge_hour == DEFAULT_TRIP_JUDGE_HOUR

        entry4 = StubEntry(entry_id="stub4")
        entry4.options = {CONF_TRIP_JUDGE_HOUR: "noon"}
        manager4 = TripCountData(hass, entry4)
        with caplog.at_level(logging.WARNING):
            await manager4.async_initialize()
        assert manager4.trip_judge_hour == DEFAULT_TRIP_JUDGE_HOUR
        assert "invalid trip_judge_hour" in caplog.text

        caplog.clear()
        entry5 = StubEntry(entry_id="stub5")
        entry5.options = {CONF_TRIP_JUDGE_HOUR: 31}
        manager5 = TripCountData(hass, entry5)
        with caplog.at_level(logging.WARNING):
            await manager5.async_initialize()
        assert manager5.trip_judge_hour == 23
        assert "outside 0-23" in caplog.text

    asyncio.run(scenario())


def test_static_registration_survives_partial_failure(tmp_path):
    """A failing static call must not mark the failed prefix done (F-566).

    done.add runs AFTER the await: if the first call succeeds and the
    second raises, the ledger holds only the first prefix and a retry
    registers exactly the missing one. The regression (done.add BEFORE
    the await) would mark both prefixes done and silently skip
    /trip_count/www forever.
    """

    async def scenario():
        from custom_components.trip_count import web as web_mod

        hass = make_hass(tmp_path)
        stub = hass.http
        fail_path = {"url": None}
        original = stub.async_register_static_paths

        async def flaky_register(configs):
            """Match http.async_register_static_paths(configs)."""
            for config in configs:
                if config.url_path == fail_path["url"]:
                    raise RuntimeError("static registration boom")
            await original(configs)

        stub.async_register_static_paths = flaky_register
        fail_path["url"] = "/trip_count/www"
        with pytest.raises(RuntimeError):
            await web_mod.async_setup_web(hass)
        flags = hass.data[web_mod.WEB_DATA_KEY]
        # The first prefix IS recorded; the failed one must NOT be.
        assert flags["static_done"] == {"/trip_count"}
        assert [c.url_path for c in stub.static_configs] == ["/trip_count"]

        # Retry (entry reload) registers exactly the missing prefix.
        # The stub records cumulatively; clear it so this phase asserts
        # only what the retry itself registered.
        stub.static_configs.clear()
        fail_path["url"] = None
        await web_mod.async_setup_web(hass)
        assert [c.url_path for c in stub.static_configs] == ["/trip_count/www"]
        assert flags["static_done"] == {"/trip_count", "/trip_count/www"}

    asyncio.run(scenario())


def test_setup_web_registers_views_and_hub_page(tmp_path):
    """async_setup_web registers 3 views and the hub descriptor (F-571).

    The registration face had zero assertions: a silently dropped view or
    a hub descriptor with a wrong module URL would only surface in a
    browser. The pins: view names, the login-level auth surface, the
    descriptor shape, and no duplicate page on a reload.
    """

    async def scenario():
        from custom_components.trip_count import web as web_mod
        from custom_components.trip_count.const import (
            HUB_PAGE_ID,
            HUB_REGISTRY_KEY,
        )

        hass = make_hass(tmp_path)
        hass.data[HUB_REGISTRY_KEY] = {}
        await web_mod.async_setup_web(hass)
        names = sorted(view.name for view in hass.http.views)
        assert names == [
            "api:trip_count:data",
            "api:trip_count:mark_day",
            "api:trip_count:undo_day",
        ]
        assert all(view.requires_auth for view in hass.http.views)
        descriptor = hass.data[HUB_REGISTRY_KEY].get(HUB_PAGE_ID)
        assert descriptor is not None
        assert descriptor["module_url"].startswith("/trip_count/panel.js")
        assert descriptor["element"] == web_mod.PANEL_ELEMENT

        # A reload (flags intact) must not duplicate the page.
        await web_mod.async_setup_web(hass)
        assert list(hass.data[HUB_REGISTRY_KEY]) == [HUB_PAGE_ID]

    asyncio.run(scenario())


def test_options_flow_survives_bad_options(tmp_path, caplog):
    """A hand-edited bad options value must not brick the form (F-586).

    The GET default shares the runtime reader: 'noon' falls back to 4
    with a WARNING, a non-bool cleanable_reset falls back to True —
    the options page stays openable so the value can be fixed in the
    UI (the old bare int() raised ValueError on the GET itself).
    """

    async def scenario():
        hass = make_hass(tmp_path)
        entry = StubEntry()
        entry.options = {
            CONF_TRIP_JUDGE_HOUR: "noon",
            CONF_CLEANABLE_RESET: "false",
        }

        class FakeConfigEntries:
            def async_get_known_entry(self, entry_id):
                """Match ConfigEntries.async_get_known_entry(entry_id)."""
                return entry

        hass.config_entries = FakeConfigEntries()
        flow = TripCountOptionsFlow()
        flow.hass = hass
        flow.handler = entry.entry_id
        with caplog.at_level(logging.WARNING):
            shown = await flow.async_step_init(None)
        defaults = _marker_defaults(shown["data_schema"])
        assert defaults[CONF_TRIP_JUDGE_HOUR] == 4
        assert defaults[CONF_CLEANABLE_RESET] is True
        assert "invalid trip_judge_hour" in caplog.text
        assert "invalid cleanable_reset" in caplog.text

    asyncio.run(scenario())


def test_sensors_consume_trip_judge_hour():
    """Sensors read the CONFIGURED judge hour, not the default (F-590).

    A 10:00-22:00 same-day segment is a plain outing at 4:00 but a
    business trip at 12:00: if any sensor stopped forwarding
    manager.trip_judge_hour and fell back to the default, this flips.
    """

    from types import SimpleNamespace

    from custom_components.trip_count.logic import DATA_TRIPS
    from custom_components.trip_count.sensor import TripCountYearSensor

    segment = [
        {
            "start": "2026-08-20T10:00:00+08:00",
            "end": "2026-08-20T22:00:00+08:00",
        }
    ]
    manager12 = SimpleNamespace(
        entry=StubEntry(), data={DATA_TRIPS: segment}, trip_judge_hour=12
    )
    assert TripCountYearSensor(manager12, 2026).native_value == 1
    manager4 = SimpleNamespace(
        entry=StubEntry(), data={DATA_TRIPS: segment}, trip_judge_hour=4
    )
    assert TripCountYearSensor(manager4, 2026).native_value == 0
    # F-585 nail: the droppable stats are gauges, never monotonic totals.
    from custom_components.trip_count.sensor import (
        TripCountMonthSensor,
        TripCountTripsSensor,
    )

    for sensor in (
        TripCountYearSensor(manager4, 2026),
        TripCountMonthSensor(manager4),
        TripCountTripsSensor(manager4),
    ):
        assert sensor.state_class == "measurement", type(sensor).__name__
