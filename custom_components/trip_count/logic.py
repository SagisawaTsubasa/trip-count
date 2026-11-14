"""Pure counting logic for the trip_count integration.

This module intentionally does not import Home Assistant so that it can be
unit tested with a plain Python interpreter.
"""

from datetime import date, datetime, time, timedelta
from typing import Dict, Iterable, Optional

KEEP_DAILY_HOURS = 7

# Storage keys. Single source of truth; const.py re-exports these.
DATA_AWAY_SINCE = "away_since"
DATA_DAILY_HOURS = "daily_hours"
DATA_DAYS = "days"
DATA_LAST_COUNTED = "last_counted"
DATA_TRIP_START = "trip_start"


def _parse_datetime(value: object) -> Optional[datetime]:
    """Parse a datetime from an ISO string, or return the value unchanged."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def _parse_date(value: object) -> Optional[date]:
    """Parse a date from an ISO string, or return the value unchanged."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def next_boundary(after: datetime, boundary_hour: int) -> datetime:
    """Return the first day boundary crossing strictly after the given time."""
    candidate = after.replace(hour=boundary_hour, minute=0, second=0, microsecond=0)
    if candidate <= after:
        candidate = candidate + timedelta(days=1)
    return candidate


def iter_crossings(
    start: datetime, end: datetime, boundary_hour: int
) -> Iterable[datetime]:
    """Yield day boundary crossings in the half-open interval (start, end]."""
    crossing = next_boundary(start, boundary_hour)
    while crossing <= end:
        yield crossing
        crossing = next_boundary(crossing, boundary_hour)


def count_days_by_year(
    start: datetime, end: datetime, boundary_hour: int
) -> Dict[int, int]:
    """Count boundary crossings in (start, end] grouped by crossing year."""
    counts: Dict[int, int] = {}
    for crossing in iter_crossings(start, end, boundary_hour):
        counts[crossing.year] = counts.get(crossing.year, 0) + 1
    return counts


def reconcile_days(data: dict, now: datetime, boundary_hour: int) -> int:
    """Count day boundaries not yet counted for the current trip.

    Returns the number of newly counted days.
    """
    trip_start = data.get(DATA_TRIP_START)
    if trip_start is None:
        return 0
    started = _parse_datetime(trip_start)
    if started is None:
        return 0

    range_start = started
    last = data.get(DATA_LAST_COUNTED)
    if last is not None:
        last_date = _parse_date(last)
        if last_date is not None:
            range_start = datetime.combine(last_date, time.max, tzinfo=started.tzinfo)

    counts = count_days_by_year(range_start, now, boundary_hour)
    for year, amount in counts.items():
        days = data.setdefault(DATA_DAYS, {})
        days[str(year)] = days.get(str(year), 0) + amount

    latest = None
    for crossing in iter_crossings(started, now, boundary_hour):
        latest = crossing
    if latest is not None:
        data[DATA_LAST_COUNTED] = latest.date().isoformat()

    return sum(counts.values())


def add_elapsed_hours(daily: Dict[str, float], start: datetime, end: datetime) -> None:
    """Add the elapsed hours between start and end to per-day buckets."""
    if end <= start:
        return
    current = start
    tzinfo = start.tzinfo
    while current < end:
        next_day_start = datetime.combine(
            current.date() + timedelta(days=1), time.min, tzinfo=tzinfo
        )
        segment_end = min(end, next_day_start)
        if segment_end > current:
            key = current.date().isoformat()
            seconds = (segment_end - current).total_seconds()
            daily[key] = daily.get(key, 0.0) + seconds / 3600.0
        current = segment_end


def snapshot_hours(data: dict, now: datetime) -> float:
    """Accumulate hours since the last snapshot and update the snapshot time.

    Returns the number of hours that were added.
    """
    away_since = data.get(DATA_AWAY_SINCE)
    if away_since is None:
        return 0.0
    started = _parse_datetime(away_since)
    if started is None:
        data[DATA_AWAY_SINCE] = now.isoformat()
        return 0.0
    added = 0.0
    if now > started:
        daily = data.setdefault(DATA_DAILY_HOURS, {})
        add_elapsed_hours(daily, started, now)
        added = (now - started).total_seconds() / 3600.0
    data[DATA_AWAY_SINCE] = now.isoformat()
    return added


def prune_daily_hours(
    daily: Dict[str, float], now: datetime, keep_days: int = KEEP_DAILY_HOURS
) -> bool:
    """Remove daily hour buckets older than the retention window.

    Returns True when buckets were removed.
    """
    cutoff = now.date() - timedelta(days=keep_days - 1)
    removed = False
    for key in list(daily):
        day = _parse_date(key)
        if day is not None and day < cutoff:
            del daily[key]
            removed = True
    return removed


def total_hours(data: dict, now: datetime) -> float:
    """Return the total hours away over the retention window."""
    total = sum(data.get(DATA_DAILY_HOURS, {}).values())
    away_since = data.get(DATA_AWAY_SINCE)
    if away_since is not None:
        started = _parse_datetime(away_since)
        if started is not None and now > started:
            total += (now - started).total_seconds() / 3600.0
    return total


def today_hours(data: dict, now: datetime) -> float:
    """Return the hours away for today."""
    return float(data.get(DATA_DAILY_HOURS, {}).get(now.date().isoformat(), 0.0))


def current_trip_hours(data: dict, now: datetime) -> float:
    """Return the live hours away for the current trip."""
    trip_start = data.get(DATA_TRIP_START)
    if trip_start is None:
        return 0.0
    started = _parse_datetime(trip_start)
    if started is None:
        return 0.0
    return max(0.0, (now - started).total_seconds() / 3600.0)
