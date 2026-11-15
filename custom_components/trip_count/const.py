"""Constants for the trip_count integration."""

# Storage keys for the trips segment list live in logic.py (single source of
# truth); entity and service constants live here.
ATTR_DAY_N = "day_n"
ATTR_SINCE = "since"
CLEANABLE_RESET_HOURS = 48
CONF_CLEANABLE_RESET = "cleanable_reset"
# Business-trip decision point (local wall-clock hour, 0-23): a segment
# crossing it counts as a business trip. Configurable via options.
CONF_TRIP_JUDGE_HOUR = "trip_judge_hour"
DATA_CLEANABLE = "cleanable"
DATA_CLEANABLE_UNTIL = "cleanable_until"
DEFAULT_CLEANABLE_RESET = True
DEFAULT_TRIP_JUDGE_HOUR = 4
DOMAIN = "trip_count"
PLATFORMS = ("binary_sensor", "button", "sensor", "switch")
SERVICE_ATTR_DATE = "date"
SERVICE_BACK = "back"
SERVICE_DEPART = "depart"
SERVICE_MARK_DAY = "mark_day"
SERVICE_UNDO_DAY = "undo_day"
STORAGE_VERSION = 2
UPDATE_INTERVAL = 300

# FumihaHub 页面接入契约（fumiha_hub/registry.py 模块文档）：两个字符串常量
# + 一个 dict，按契约在本仓复制字面量，绝不 import 壳包。探针 = 键存在 ⇔
# 壳条目已加载且未删除；绝不能自己 setdefault 创建该 dict（无壳环境下页面
# 会因此永久不可达）。壳条目禁用（仅 unload，dict 保留）期间本页在壳内不可
# 达为已知边界（FXH-F-026），恢复靠重新启用壳。
HUB_REGISTRY_KEY = "fumiha_hub_registry"
HUB_BUS_EVENT_PAGE_CHANGED = "fumiha_hub_page_changed"
HUB_PAGE_ID = "trip_count.main"
HUB_PAGE_TITLE = "出差天数统计"
HUB_PAGE_ORDER = 70
