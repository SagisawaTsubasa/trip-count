"""Constants for the trip_count integration."""

# Storage keys for the trips segment list live in logic.py (single source of
# truth); entity and service constants live here.
ATTR_DAY_N = "day_n"
ATTR_SINCE = "since"
CLEANABLE_RESET_HOURS = 48
CONF_CLEANABLE_RESET = "cleanable_reset"
DATA_CLEANABLE = "cleanable"
DATA_CLEANABLE_UNTIL = "cleanable_until"
DEFAULT_CLEANABLE_RESET = True
DEVICE_NAME = "出差天数统计"
DOMAIN = "trip_count"
PLATFORMS = ("binary_sensor", "button", "sensor", "switch")
SERVICE_ATTR_DATE = "date"
SERVICE_BACK = "back"
SERVICE_DEPART = "depart"
SERVICE_MARK_DAY = "mark_day"
SERVICE_UNDO_DAY = "undo_day"
STORAGE_VERSION = 2
UPDATE_INTERVAL = 300
