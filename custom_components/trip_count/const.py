"""Constants for the trip_count integration."""

CLEANABLE_RESET_HOURS = 48
CONF_AWAY_STATES = "away_states"
CONF_BOUNDARY_HOUR = "boundary_hour"
CONF_CLEANABLE_RESET = "cleanable_reset"
CONF_DAYS = "days"
CONF_ENTITY_ID = "entity_id"
CONF_YEAR = "year"
DATA_BOUNDARY_HOUR = "boundary_hour"
DATA_CLEANABLE = "cleanable"
DATA_CLEANABLE_UNTIL = "cleanable_until"
DEFAULT_AWAY_STATES = ["设备群 - 离线"]
DEFAULT_BOUNDARY_HOUR = 0
DEFAULT_CLEANABLE_RESET = True
DEVICE_NAME = "出差天数统计"
DOMAIN = "trip_count"
PLATFORMS = ("binary_sensor", "sensor", "switch")
STORAGE_VERSION = 1
UPDATE_INTERVAL = 300
