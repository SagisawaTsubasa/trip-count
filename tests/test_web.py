"""REST endpoint tests for the web layer over real aiohttp routing.

Nail for trip-viz-124 R1 #7: the three REST endpoints had no automated
coverage, so a broken view only surfaced in the browser. The views are
registered through HomeAssistantView.register (the same handler factory
and routing HA core uses) on a real aiohttp application; a middleware
marks the request authenticated exactly like HA's auth middleware does
(components/http/auth.py sets request[KEY_AUTHENTICATED]) — the
endpoints are login-level since R1 #1, so no admin user is involved.
hass.http is only stubbed where a bare HomeAssistant has no http
component at all (make_hass).
"""

import asyncio
from datetime import timedelta

import pytest

pytest.importorskip("homeassistant")

from aiohttp import web as aiohttp_web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from test_manager import StubEntry, make_hass  # noqa: E402

import homeassistant.util.dt as dt_util  # noqa: E402
from custom_components.trip_count import (  # noqa: E402
    DOMAIN,
    SERVICE_MARK_DAY,
    SERVICE_UNDO_DAY,
    TripCountData,
)
from custom_components.trip_count.logic import DATA_TRIPS  # noqa: E402
from custom_components.trip_count.web import (  # noqa: E402
    API_BASE,
    DataView,
    _DayMutationView,
)
from homeassistant.helpers.http import KEY_AUTHENTICATED  # noqa: E402


def _build_app(hass) -> aiohttp_web.Application:
    """Register the web views on a real aiohttp app, logged in."""

    @aiohttp_web.middleware
    async def _login_bypass(request, handler):
        request[KEY_AUTHENTICATED] = True
        return await handler(request)

    app = aiohttp_web.Application(middlewares=[_login_bypass])
    app["hass"] = hass
    for view in (
        DataView(),
        _DayMutationView(SERVICE_MARK_DAY),
        _DayMutationView(SERVICE_UNDO_DAY),
    ):
        # R2 #3: pin the auth surface on the class attributes themselves.
        # HA 2026.1.3's HomeAssistantView (helpers/http.py) declares only
        # requires_auth; auth is enforced by HA's auth middleware reading
        # request[KEY_AUTHENTICATED], which the middleware above mirrors.
        # R3 #6: the pin asserts the PROJECT property "no admin gate"
        # (getattr default False), not the framework's current shape — a
        # harmless upstream `requires_admin = False` class attribute must
        # not turn this red, while `requires_admin = None` (meaningless)
        # fails the `is False` identity.
        assert view.requires_auth is True
        assert getattr(view, "requires_admin", False) is False
        view.register(hass, app, app.router)
    return app


async def _setup_manager(tmp_path):
    """Return (hass, manager) registered as the loaded entry's runtime.

    The views read the manager from hass.data[DOMAIN] (web._get_manager),
    mirroring what async_setup_entry installs.
    """
    hass = make_hass(tmp_path)
    entry = StubEntry()
    manager = TripCountData(hass, entry)
    await manager.async_initialize()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = manager
    return hass, manager


async def _make_client(hass) -> TestClient:
    client = TestClient(TestServer(_build_app(hass)))
    await client.start_server()
    return client


def test_data_view_503_without_manager(tmp_path):
    """GET /data and the POST endpoints return 503 before any entry loads."""

    async def scenario():
        hass = make_hass(tmp_path)
        client = await _make_client(hass)
        try:
            resp = await client.get(f"{API_BASE}/data")
            assert resp.status == 503
            assert await resp.json() == {"ok": False, "error": "集成未加载"}
            resp = await client.post(
                f"{API_BASE}/mark_day", json={"date": "2026-08-25"}
            )
            assert resp.status == 503
            assert await resp.json() == {"ok": False, "error": "集成未加载"}
        finally:
            await client.close()

    asyncio.run(scenario())


def test_data_view_serves_derived_payload(tmp_path):
    """GET /data serves the ok payload from the loaded manager."""

    async def scenario():
        hass, _manager = await _setup_manager(tmp_path)
        client = await _make_client(hass)
        try:
            resp = await client.get(f"{API_BASE}/data")
            assert resp.status == 200
            body = await resp.json()
            assert body["ok"] is True
            assert body["trips"] == []
            assert "now" in body
            assert "years" in body and "months" in body
            # Full payload key set (wire contract): the hours maps are the
            # heatmap's only data source — a renamed key must turn red here
            # (the DOM tests read the mock, not web.py).
            assert set(body) == {
                "ok",
                "now",
                "trips",
                "cleanable",
                "cleanable_until",
                "years",
                "months",
                "trips_per_year",
                "trip_count",
                "longest",
                "open_trip",
                "day_n",
                "hours",
                "years_hours",
            }
            assert body["hours"] == {}
            assert body["years_hours"] == {}
        finally:
            await client.close()

    asyncio.run(scenario())


def test_post_400_branches(tmp_path):
    """Both POST endpoints answer 400 for bad JSON / date shapes."""

    async def scenario():
        hass, _manager = await _setup_manager(tmp_path)
        client = await _make_client(hass)
        try:
            resp = await client.post(f"{API_BASE}/mark_day", data="not-json")
            assert resp.status == 400
            assert (await resp.json())["error"] == "请求体不是合法 JSON"
            resp = await client.post(f"{API_BASE}/mark_day", json={"day": "2026-08-25"})
            assert resp.status == 400
            assert (await resp.json())["error"] == "缺少 date 字段(YYYY-MM-DD)"
            resp = await client.post(
                f"{API_BASE}/mark_day", json={"date": "25/08/2026"}
            )
            assert resp.status == 400
            assert (await resp.json())["error"].startswith("日期格式无效")
        finally:
            await client.close()

    asyncio.run(scenario())


def test_post_error_key_paths(tmp_path):
    """Service rejections surface as 400 with the translation error_key."""

    async def scenario():
        hass, manager = await _setup_manager(tmp_path)
        client = await _make_client(hass)
        try:
            resp = await client.post(
                f"{API_BASE}/mark_day", json={"date": "2099-01-01"}
            )
            assert resp.status == 400
            assert (await resp.json())["error_key"] == "mark_day_future"
            manager.data[DATA_TRIPS] = [
                {
                    "start": (dt_util.now() - timedelta(hours=1)).isoformat(),
                    "end": None,
                }
            ]
            resp = await client.post(
                f"{API_BASE}/undo_day",
                json={"date": dt_util.now().date().isoformat()},
            )
            assert resp.status == 400
            assert (await resp.json())["error_key"] == "undo_day_in_open_trip"
        finally:
            await client.close()

    asyncio.run(scenario())


def test_mark_then_undo_round_trip(tmp_path):
    """POST mark_day then undo_day mutate storage and echo the payload.

    R2 #3: the marked payload is asserted on its FULL shape — every key
    the panel and the Lovelace card consume (years, months, trips_per_year,
    trip_count, longest.days, open_trip, day_n, cleanable, cleanable_until,
    trips[].start/end and longest.start/end — the literal wire keys
    panel.js/card.js read) — so renaming a payload key in web.py turns
    this suite red instead of silently breaking both frontends (the DOM
    tests read the mock, not web.py).
    """

    async def scenario():
        hass, _manager = await _setup_manager(tmp_path)
        client = await _make_client(hass)
        try:
            yesterday = (dt_util.now() - timedelta(days=1)).date()
            resp = await client.post(
                f"{API_BASE}/mark_day", json={"date": yesterday.isoformat()}
            )
            assert resp.status == 200
            body = await resp.json()
            assert body["ok"] is True
            assert len(body["trips"]) == 1
            year = yesterday.year
            # JSON object keys are always strings on the wire — this is the
            # exact shape panel.js/card.js consume (numeric access coerces).
            assert body["years"] == {str(year): 1}
            assert body["months"] == {str(year): {str(yesterday.month): 1}}
            assert body["trips_per_year"] == {str(year): 1}
            assert body["trip_count"] == 1
            assert body["longest"]["days"] == 1
            assert body["longest"]["start"] == body["trips"][0]["start"]
            # Wire-format line keys (R3 #5): trips entries travel with the
            # literal "start"/"end" keys panel.js and card.js read; a
            # renamed logic.TRIP_END must turn THIS suite red — test_logic
            # asserts via the constants, so without this nail every closed
            # segment silently became "open" in both frontends.
            trip = body["trips"][0]
            assert set(trip) == {"start", "end"}
            assert trip["end"] is not None
            assert set(body["longest"]) == {"start", "end", "days"}
            assert body["open_trip"] is None
            assert body["day_n"] is None
            assert body["cleanable"] is False
            assert body["cleanable_until"] is None
            resp = await client.post(
                f"{API_BASE}/undo_day", json={"date": yesterday.isoformat()}
            )
            assert resp.status == 200
            undone = await resp.json()
            assert undone["trips"] == []
            assert undone["years"] == {}
            assert undone["months"] == {}
            assert undone["trips_per_year"] == {}
            assert undone["trip_count"] == 0
            assert undone["longest"] is None
            assert undone["open_trip"] is None
            assert undone["day_n"] is None
        finally:
            await client.close()

    asyncio.run(scenario())


def test_real_static_resource_canonical_is_prefix(tmp_path):
    """A real aiohttp StaticResource's canonical IS the registered prefix.

    Anti-invention nail (trip-viz-124 R3 #1/#3): the R2 guard read
    `resource.canonical` off router.resources() and the R2 stub
    "mirrored" it by inventing a fake surface — no gate ever compared
    either against a real aiohttp object. The R3 report claimed the
    attribute does not exist on aiohttp 3.13.3, citing a probe whose
    D2-RESOURCE line had actually queried the private _canonical_path
    under a "canonical=" label; THIS nail, run against real aiohttp
    3.13.3 in the VM gate, falsified that premise — canonical equals
    the registered prefix (it is abstract on AbstractResource, so every
    concrete resource implements it). The true shape is pinned here so
    any future guard or stub assuming a different canonical contract
    turns red in CI.
    """
    resource = aiohttp_web.StaticResource("/trip_count", str(tmp_path))
    assert resource.canonical == "/trip_count"


def test_data_view_open_trip_full_shape(tmp_path, monkeypatch):
    """GET /data pins the OPEN-segment wire shape (F-567) + hours map.

    The R2 full-shape nail only exercised a CLOSED segment; open trips
    ride different branches (open_trip dict, day_n, open-ended longest)
    and hours/years_hours are the heatmap's only data source. A dropped
    branch or renamed key must turn red here, not in a browser.
    The clock is frozen at noon (F-591): on the real clock a run in
    the first ~18s after midnight rounds today's few covered seconds
    to 0.0 and this nail would flake once a day in CI.
    """
    fixed = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(dt_util, "now", lambda: fixed)

    async def scenario():
        hass, manager = await _setup_manager(tmp_path)
        now = fixed
        manager.data[DATA_TRIPS] = [
            {"start": (now - timedelta(days=2)).isoformat(), "end": None}
        ]
        client = await _make_client(hass)
        try:
            resp = await client.get(f"{API_BASE}/data")
            assert resp.status == 200
            body = await resp.json()
            trip = body["trips"][0]
            assert body["open_trip"] == trip
            assert body["open_trip"]["end"] is None
            assert isinstance(body["day_n"], int) and body["day_n"] >= 2
            # The open segment crosses judge points and qualifies as the
            # longest business trip (days = judge days, >= 1).
            assert body["longest"]["days"] >= 1
            assert body["longest"]["end"] is None
            assert body["trip_count"] == 1
            # hours: every day from the start through today carries hours.
            assert body["hours"], "hours map must not be empty"
            assert now.date().isoformat() in body["hours"]
            for val in body["hours"].values():
                assert isinstance(val, (int, float)) and val > 0
            assert body["years_hours"], "years_hours must not be empty"
        finally:
            await client.close()

    asyncio.run(scenario())


def test_data_view_uses_configured_judge_hour(tmp_path):
    """The payload derivation reads the CONFIGURED judge hour (F-590).

    A 10:00-22:00 same-day segment is a plain outing at the default
    4:00 but a business trip at 12:00. Hard-wiring web.py back to the
    default would keep every default-hour test green — this flips.
    """

    async def scenario():
        hass, manager = await _setup_manager(tmp_path)
        manager.trip_judge_hour = 12
        base = dt_util.now().replace(minute=0, second=0, microsecond=0)
        manager.data[DATA_TRIPS] = [
            {
                "start": base.replace(hour=10).isoformat(),
                "end": base.replace(hour=22).isoformat(),
            }
        ]
        client = await _make_client(hass)
        try:
            resp = await client.get(f"{API_BASE}/data")
            assert resp.status == 200
            body = await resp.json()
            assert body["trip_count"] == 1
            assert body["years"][str(base.year)] == 1
            assert body["longest"]["days"] == 1
            assert body["hours"] == {base.date().isoformat(): 12.0}
        finally:
            await client.close()

    asyncio.run(scenario())
