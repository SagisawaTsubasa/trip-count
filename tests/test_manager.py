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
    SERVICE_MARK_DAY,
    TripCountData,
    _async_update_listener,
    _register_services,
)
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
