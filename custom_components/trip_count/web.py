"""Web layer: trip data REST views + FumihaHub shell page registration.

Same architecture as the water-heater panel: a zero-build custom element
in ``static/``, mounted by the FumihaHub shell as a page module. Read
payloads are derived at request time from the trips segment list (the
single source of truth); the two mutation endpoints delegate to the
runtime manager so persistence and entity refresh share the service
path. Hub-only by design — without the shell the page is unreachable
(known boundary), logged at INFO, never silently swallowed.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

from aiohttp import web

import homeassistant.util.dt as dt_util
from homeassistant.components.http import (
    HomeAssistantView,
    StaticPathConfig,
)
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError

from .const import (
    DATA_CLEANABLE,
    DATA_CLEANABLE_UNTIL,
    DOMAIN,
    HUB_BUS_EVENT_PAGE_CHANGED,
    HUB_PAGE_ID,
    HUB_PAGE_ORDER,
    HUB_PAGE_TITLE,
    HUB_REGISTRY_KEY,
    SERVICE_ATTR_DATE,
    SERVICE_MARK_DAY,
    SERVICE_UNDO_DAY,
)
from .logic import (
    DATA_TRIPS,
    TRIP_END,
    TRIP_START,
    current_trip_day_n,
    days_by_month,
    days_by_year,
    hours_by_day,
    hours_by_year,
    longest_trip,
    open_trip,
    trip_count,
    trip_judged_day_count,
    trips_per_year,
)

_LOGGER = logging.getLogger(__name__)

WEB_DATA_KEY = f"{DOMAIN}_web_registered"
URL_BASE = f"/{DOMAIN}"
API_BASE = f"/api/{DOMAIN}"
PANEL_ELEMENT = "trip-count-page"
PANEL_ICON = "mdi:bag-suitcase-outline"


def _get_manager(hass: HomeAssistant) -> Any | None:
    """Return the (single-entry) runtime manager, or None while unset."""
    managers = hass.data.get(DOMAIN) or {}
    return next(iter(managers.values()), None)


def _data_payload(manager: Any) -> dict[str, Any]:
    """Assemble the read payload: segments plus read-time derived stats.

    Derived fields use the same logic.py functions as the sensors, so the
    panel, the Lovelace card and the entity states can never drift apart.
    """
    now = dt_util.now()
    data = manager.data
    judge_hour = manager.trip_judge_hour
    years = days_by_year(data, now, judge_hour)
    longest = longest_trip(data, now, judge_hour)
    open_segment = open_trip(data)
    return {
        "ok": True,
        "now": now.isoformat(),
        "trips": list(data.get(DATA_TRIPS, [])),
        "cleanable": bool(data.get(DATA_CLEANABLE, False)),
        "cleanable_until": data.get(DATA_CLEANABLE_UNTIL),
        "years": years,
        "months": {
            str(year): days_by_month(data, now, judge_hour, year) for year in years
        },
        "trips_per_year": trips_per_year(data, now, judge_hour),
        "trip_count": trip_count(data, now, judge_hour),
        "longest": None
        if longest is None
        else {
            "start": longest.get(TRIP_START),
            "end": longest.get(TRIP_END),
            "days": trip_judged_day_count(longest, now, judge_hour),
        },
        "open_trip": open_segment,
        "day_n": current_trip_day_n(data, now),
        # Heatmap source: away hours per ISO day over ALL segments.
        "hours": {
            day.isoformat(): val for day, val in sorted(hours_by_day(data, now).items())
        },
        "years_hours": {
            str(year): val for year, val in sorted(hours_by_year(data, now).items())
        },
    }


class DataView(HomeAssistantView):
    """GET /api/trip_count/data — segments + derived statistics.

    Login-only (requires_auth), deliberately the same permission as the
    service layer: depart/back/mark_day/undo_day carry no admin gate, so
    an admin lock here only broke non-admin dashboards (family tablets)
    without adding secrecy — the same data is visible through the
    entities anyway (trip-viz-124 R1 #1).
    """

    url = f"{API_BASE}/data"
    name = f"api:{DOMAIN}:data"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        """Serve the full read payload for panel and card."""
        hass = request.app["hass"]
        manager = _get_manager(hass)
        if manager is None:
            return self.json({"ok": False, "error": "集成未加载"}, status_code=503)
        return self.json(_data_payload(manager))


class _DayMutationView(HomeAssistantView):
    """Shared POST shape for mark_day / undo_day (body: {"date": ...}).

    Login-only, mirroring the services it delegates to: the REST layer
    must not be stricter than the service bus for the same mutation
    (trip-viz-124 R1 #1).
    """

    requires_auth = True

    def __init__(self, service: str) -> None:
        """Remember which manager method this instance calls."""
        self._service = service
        # Distinct url/name per instance; HomeAssistantView registers both.
        self.url = f"{API_BASE}/{service}"
        self.name = f"api:{DOMAIN}:{service}"

    async def post(self, request: web.Request) -> web.Response:
        """Apply the day mutation and return the refreshed payload."""
        hass = request.app["hass"]
        manager = _get_manager(hass)
        if manager is None:
            return self.json({"ok": False, "error": "集成未加载"}, status_code=503)
        try:
            body = await request.json()
        except (ValueError, TypeError):
            return self.json(
                {"ok": False, "error": "请求体不是合法 JSON"}, status_code=400
            )
        if not isinstance(body, dict) or not isinstance(
            body.get(SERVICE_ATTR_DATE), str
        ):
            return self.json(
                {"ok": False, "error": "缺少 date 字段(YYYY-MM-DD)"}, status_code=400
            )
        try:
            day = date.fromisoformat(body[SERVICE_ATTR_DATE])
        except ValueError:
            return self.json(
                {"ok": False, "error": f"日期格式无效: {body[SERVICE_ATTR_DATE]!r}"},
                status_code=400,
            )
        mutate = (
            manager.async_mark_day
            if self._service == SERVICE_MARK_DAY
            else manager.async_undo_day
        )
        try:
            await mutate(day)
        except ServiceValidationError as err:
            # Surface the translation key; the panel maps it to zh text.
            return self.json(
                {"ok": False, "error_key": err.translation_key}, status_code=400
            )
        _LOGGER.info("trip_count: %s %s via web panel", self._service, day)
        return self.json(_data_payload(manager))


def _manifest_version(flags: dict) -> str:
    """Return the panel cache buster: the manifest's mtime.

    trip-viz-124 R1 #8: the previous integration-version lookup sat in a
    wide except with only a debug log, so any failure silently froze both
    the hub descriptor version and the ?ver= cache buster at a constant
    ("dev") and an upgraded panel kept loading the stale cached module.
    The mtime changes whenever the integration files are replaced and
    needs no runtime query; on failure the URL simply drops ?ver (the
    module still loads, only cached) and we warn once per HA run.
    """
    try:
        return str(int((Path(__file__).parent / "manifest.json").stat().st_mtime))
    except OSError:
        if not flags.get("version_warned"):
            _LOGGER.warning(
                "trip_count: manifest.json unreadable, serving the panel "
                "URL without a cache buster"
            )
            flags["version_warned"] = True
        return ""


def _descriptor(version: str) -> dict[str, Any]:
    """Hub-shell page descriptor (fumiha_hub registry contract)."""
    module_url = f"{URL_BASE}/panel.js" + (f"?ver={version}" if version else "")
    return {
        "id": HUB_PAGE_ID,
        "title": HUB_PAGE_TITLE,
        "icon": PANEL_ICON,
        "order": HUB_PAGE_ORDER,
        "version": version or "dev",
        "module_url": module_url,
        "element": PANEL_ELEMENT,
    }


@callback
def _register_page(hass: HomeAssistant, flags: dict) -> None:
    """Register the page into the hub shell registry, if the shell is loaded.

    探针 = HUB_REGISTRY_KEY 键存在 ⇔ 壳条目已加载且未删除（契约由
    fumiha_hub/registry.py 保证）；绝不自己创建该 dict。无壳时跳过注册
    （页面不可达为已知边界），INFO 落因且整个会话只记一次。
    每次调用都按在场性补注册：壳条目删了又加会销毁重建 registry dict，
    只看上次标记会漏（water-heater R1 P3#9 同族）。
    """
    registry = hass.data.get(HUB_REGISTRY_KEY)
    if registry is None:
        if not flags.get("hub_absent_logged"):
            _LOGGER.info("未检测到文羽面板壳（fumiha_hub），出差面板暂不注册")
            flags["hub_absent_logged"] = True
        flags["page_registered"] = False
        return
    if HUB_PAGE_ID not in registry:
        registry[HUB_PAGE_ID] = _descriptor(_manifest_version(flags))
        hass.bus.async_fire(
            HUB_BUS_EVENT_PAGE_CHANGED, {"id": HUB_PAGE_ID, "action": "register"}
        )
        _LOGGER.info("出差天数统计面板已注册到文羽面板壳（%s）", HUB_PAGE_ID)
    flags["page_registered"] = True


@callback
def _teardown_page(hass: HomeAssistant) -> None:
    registry = hass.data.get(HUB_REGISTRY_KEY)
    if registry is not None and registry.pop(HUB_PAGE_ID, None) is not None:
        hass.bus.async_fire(
            HUB_BUS_EVENT_PAGE_CHANGED,
            {"id": HUB_PAGE_ID, "action": "unregister"},
        )


def _make_started_recheck(hass: HomeAssistant, flags: dict):
    @callback
    def _recheck(event: Event) -> None:
        # 一次性监听触发后 HA 已自动移除，置 None 防 unload 时再 unsub 报
        # "Unable to remove unknown job listener"（water-heater R1 P3#6）
        flags["started_recheck"] = None
        _LOGGER.debug("HA started: re-checking hub page registration")
        _register_page(hass, flags)

    return _recheck


def _make_page_watch(hass: HomeAssistant, flags: dict):
    @callback
    def _watch(event: Event) -> None:
        # 壳条目删后重加会销毁重建 registry dict，我们注册的页会丢且契约无
        # registry-ready 事件；借任何消费者的注册/注销活动重查补注册。
        # shortcut: 壳重建后若无任何消费者活动，仍需本集成 reload 才恢复
        # （fumiha_hub registry 契约明示 consumers re-register on next reload）
        _register_page(hass, flags)

    return _watch


async def async_setup_web(hass: HomeAssistant) -> None:
    """Register static assets, REST views and the hub page (once per HA run)."""
    flags: dict = hass.data.setdefault(WEB_DATA_KEY, {})

    if not flags.get("views"):
        hass.http.register_view(DataView())
        hass.http.register_view(_DayMutationView(SERVICE_MARK_DAY))
        hass.http.register_view(_DayMutationView(SERVICE_UNDO_DAY))
        flags["views"] = True

    # Static roots (panel + Lovelace card asset under /trip_count/www).
    # Nested prefixes need NO specific order — aiohttp 3.13.3 (the version
    # HA 2026.1.3 pins) resolves /trip_count/www/* to the /trip_count/www
    # resource regardless of registration order (VM-verified, R2 #1).
    # Half-registration window defense (trip-viz-124 R3 #1): per-prefix
    # all-or-nothing registration with the flags["static_done"] set as the
    # exact ledger — a failed call for one prefix leaves the other
    # recorded, and a retry registers exactly the missing one (HA's batch
    # register loop leaves earlier resources live when a later one
    # raises). Deliberately NO router introspection: the R2 guard read
    # `resource.canonical` off router.resources(), coupling the ledger to
    # aiohttp internals. The R3 report's AttributeError premise was
    # falsified by our own VM nail — canonical == the prefix DOES exist
    # on 3.13.3 (the earlier probe's D2-RESOURCE line had queried the
    # private _canonical_path under a "canonical=" label) — but the
    # coupling was still wrong-shaped bookkeeping: it re-derives state
    # the flags already hold and would mis-skip if a foreign resource's
    # canonical collided with our url_path. Flags bookkeeping never
    # touches the router's shape.
    done = flags.setdefault("static_done", set())
    static_dir = Path(__file__).parent / "static"
    www_dir = Path(__file__).parent / "www"
    for config in (
        StaticPathConfig(URL_BASE, str(static_dir), cache_headers=False),
        StaticPathConfig(f"{URL_BASE}/www", str(www_dir), cache_headers=False),
    ):
        if config.url_path in done:
            continue
        await hass.http.async_register_static_paths([config])
        done.add(config.url_path)

    _register_page(hass, flags)

    if not flags.get("started_recheck") and not hass.is_running:
        # 壳条目可能晚于本集成加载；started 时全量就位，重查一次。
        # HA 已运行（条目 reload 重进此处）时不再挂一次性监听——started
        # 不会再触发，挂着只是死监听
        flags["started_recheck"] = hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STARTED, _make_started_recheck(hass, flags)
        )

    if not flags.get("page_watch"):
        # 常驻重查监听——壳删后重加重建 registry 时借消费者活动补注册
        flags["page_watch"] = hass.bus.async_listen(
            HUB_BUS_EVENT_PAGE_CHANGED, _make_page_watch(hass, flags)
        )


@callback
def async_unload_web(hass: HomeAssistant) -> None:
    """Tear down the hub page when the last entry unloads.

    Views and static paths survive entry reloads (registered once per HA
    run, guarded by the flags in hass.data[WEB_DATA_KEY]).
    """
    flags: dict = hass.data.get(WEB_DATA_KEY) or {}
    if not flags:
        return
    if (unsub := flags.pop("page_watch", None)) is not None:
        # 先摘重查监听，防 teardown 的 page_changed 广播被自己接住而重注册
        unsub()
    if flags.get("page_registered"):
        _teardown_page(hass)
        flags["page_registered"] = False
    if (unsub := flags.pop("started_recheck", None)) is not None:
        # 已触发的一次性监听已被 HA 移除且 flags 里已置 None，这里只处理
        # "注册了但从未触发"的残留
        unsub()
