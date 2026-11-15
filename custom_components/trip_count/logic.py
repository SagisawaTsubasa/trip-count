"""Pure segment model for the trip_count integration (two-layer model).

The segment list stored under ``trips`` is the single source of truth: the
depart/back buttons (or services) open and close segments, and EVERY segment
is recorded regardless of its purpose — a 20-minute grocery run and a 3-day
business trip are both segments (registration is decoupled from
classification). Business-trip classification is derived at read time: a
segment is a business trip iff it crosses the decision point
(``judge_hour``:00 local wall clock, default 4:00, options-configurable),
and each crossed point marks its own calendar day as one business day. All
statistics (days per year/month, trip counts, longest trip) are derived at
read time and never stored; ``hours_by_day`` derives the away hours per day
over ALL segments (the heatmap source).

This module intentionally does not import Home Assistant so that it can be
unit tested with a plain Python interpreter.
"""

import logging
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, tzinfo

_LOGGER = logging.getLogger(__name__)

# Storage keys. Single source of truth.
DATA_TRIPS = "trips"
TRIP_START = "start"
TRIP_END = "end"

# Starts within this window are clamped instead of dropped: a clock behind
# real time (VM snapshot rollback, RTC-less boot before NTP sync) makes real
# segments look future-dated, and the old unconditional drop deleted them —
# including the current open trip — irreversibly. Beyond the window a start
# cannot be clock skew and is dropped with an ERROR log (trip-viz-124 R1 #3).
FUTURE_START_TOLERANCE = timedelta(hours=24)


class FutureDayError(ValueError):
    """A day after today was requested (mark_day / undo_day)."""


class OpenTripDayError(ValueError):
    """The requested day lies inside the currently open trip segment."""


def _parse_datetime(value: object, tz: tzinfo | None = None) -> datetime | None:
    """Parse an aware datetime from an ISO string, or return None.

    Segments written by this integration always carry an offset, so a naive
    timestamp means a manual ``.storage`` edit or an external tool. The
    storage-read path passes ``tz`` (the timezone of ``now``) so such entries
    are repaired by attaching the configured zone instead of crashing the
    aware/naive comparisons; internal re-parses of already-canonical segments
    leave ``tz`` unset (canonical segments are always aware, so a naive value
    there is rejected).
    """
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        if tz is None:
            return None
        _LOGGER.warning(
            "trip_count: naive datetime %r, attaching local timezone", value
        )
        parsed = parsed.replace(tzinfo=tz)
    return parsed


def _day_bounds(day: date, tz: tzinfo | None) -> tuple[datetime, datetime]:
    """Return the [00:00:00, 23:59:59.999999] bounds of a calendar day."""
    return (
        datetime.combine(day, time.min, tzinfo=tz),
        datetime.combine(day, time.max, tzinfo=tz),
    )


def _local_date(value: datetime, tz: tzinfo | None) -> date:
    """Wall-calendar date of an instant in ``tz`` (the configured zone).

    Segments carry the offset of the moment they were written; if the HA
    timezone changed since (or a hand edit wrote another offset) the
    stored wall date and the configured-zone wall date disagree. Every
    day attribution (hours, judge points, day_n, mark/undo matching)
    must ask the configured zone, never the stored offset (F-583).
    """
    if tz is None:
        return value.date()
    return value.astimezone(tz).date()


def _parse_entry(item: object, tz: tzinfo | None) -> dict | None:
    """Parse one storage entry into a canonical segment, or None if malformed."""
    if not isinstance(item, dict):
        return None
    start = _parse_datetime(item.get(TRIP_START), tz)
    if start is None:
        return None
    raw_end = item.get(TRIP_END)
    end: datetime | None = None
    if raw_end is not None:
        end = _parse_datetime(raw_end, tz)
        if end is None:
            return None
    if end is not None and end < start:
        return None
    return {
        TRIP_START: start.isoformat(),
        TRIP_END: end.isoformat() if end is not None else None,
    }


def _start_key(trip: dict) -> datetime:
    """Return the start datetime used for ordering segments."""
    start = _parse_datetime(trip[TRIP_START])
    if start is None:
        # Callers pass canonical segments produced by _parse_entry.
        raise ValueError(f"segment has no parseable start: {trip!r}")
    return start


def _sort_trips(trips: list[dict]) -> None:
    """Sort segments in place by start time."""
    trips.sort(key=_start_key)


def normalize_trips(data: dict, now: datetime) -> bool:
    """Validate and repair the segment list read from storage.

    Single defense point for bad values: malformed entries are dropped with a
    warning, at most one open segment survives (the earliest), overlapping
    segments are merged, starts more than 24h in the future are dropped with
    an ERROR log, and starts inside that tolerance (clock skew) as well as
    future end times are clamped to now. Returns True when storage must be
    rewritten (the caller persists the self-healed list).
    """
    trips = data.get(DATA_TRIPS)
    if not isinstance(trips, list):
        if trips is not None:
            _LOGGER.warning(
                "trip_count: trips is %s, resetting to empty", type(trips).__name__
            )
        data[DATA_TRIPS] = []
        return True
    parsed: list[dict] = []
    for item in trips:
        entry = _parse_entry(item, now.tzinfo)
        if entry is None:
            _LOGGER.warning("trip_count: dropping malformed trip entry: %r", item)
        else:
            parsed.append(entry)
    parsed.sort(key=_start_key)
    merged: list[dict] = []
    for trip in parsed:
        start = _parse_datetime(trip[TRIP_START])
        raw_end = trip[TRIP_END]
        end = _parse_datetime(raw_end) if raw_end is not None else None
        clamped_to_now = False
        if start > now + FUTURE_START_TOLERANCE:
            # Irreversible, so it logs at ERROR: beyond the tolerance the
            # start cannot be clock skew (a manual edit or corrupt write).
            # _parse_entry already rejects a stored end < start, so no
            # later guard is needed.
            _LOGGER.error(
                "trip_count: dropping segment starting %s: starts more than "
                "%s after now (manual edit?); this cannot be undone",
                trip[TRIP_START],
                FUTURE_START_TOLERANCE,
            )
            continue
        if start > now:
            # Inside the tolerance the start may be real clock skew: keep
            # the segment by clamping it to now instead of deleting it. A
            # closed segment's end is then still after now (end >= start),
            # so the end clamp below pins it to now and end >= start holds.
            _LOGGER.warning(
                "trip_count: segment starting %s is slightly in the future "
                "(clock skew?); clamping start to now",
                trip[TRIP_START],
            )
            trip[TRIP_START] = now.isoformat()
            start = now
            clamped_to_now = True
        if end is not None and end > now:
            _LOGGER.warning("trip_count: clamping trip end %s to now", trip[TRIP_END])
            trip[TRIP_END] = now.isoformat()
            end = now
            clamped_to_now = True
        if not merged:
            merged.append(trip)
            continue
        last = merged[-1]
        last_end = _parse_datetime(last[TRIP_END])
        if last_end is None:
            # The open trip extends through now and every remaining segment
            # is contained in it: past-dated ones by definition, and the
            # tolerance-clamped ones too (their start became now and their
            # end is pinned to now — clamped, not dropped, per R1 #3).
            _LOGGER.warning(
                "trip_count: dropping segment after open trip: %s",
                trip[TRIP_START],
            )
            continue
        if start < last_end:
            # Merge only on a real moment overlap, not on a shared date:
            # disjoint segments on the same day are two trips and must keep
            # the trip count they had in memory across a restart.
            _LOGGER.warning(
                "trip_count: merging overlapping trip segments at %s",
                trip[TRIP_START],
            )
            # A contained segment must not truncate the tail of the segment
            # covering it; only a later end (or an open segment) extends it.
            if end is None or end > last_end:
                last[TRIP_END] = trip[TRIP_END]
            continue
        if clamped_to_now and start == last_end == now:
            # R2 #5 collapse, narrowed (trip-viz-124 R3 #2): only CLOSED
            # zero-length segments deduplicate — two clamped starts both
            # became identical [now, now] entries and the trip count
            # silently grew by one per duplicate. An OPEN clamped tail is
            # the live trip instead: it merges into the previous segment
            # by reopening its end (keeping "away"); the old unconditional
            # drop deleted the current trip and changed=True wrote the
            # loss back to .storage — irreversible (F-508 family). Real
            # back-to-back segments (back home and out again) are never
            # clamped and keep counting as two trips — the pre-existing
            # contract.
            if end is None and last[TRIP_END] is not None:
                last[TRIP_END] = None
                _LOGGER.warning(
                    "trip_count: merging open clamped-to-now segment at %s "
                    "into the previous segment (clock rollback)",
                    trip[TRIP_START],
                )
                continue
            _LOGGER.warning(
                "trip_count: collapsing duplicate closed clamped-to-now segment at %s",
                trip[TRIP_START],
            )
            continue
        merged.append(trip)
    changed = merged != trips
    data[DATA_TRIPS] = merged
    return changed


def _segment_bounds(trip: dict, now: datetime) -> tuple[datetime, datetime] | None:
    """Return the (start, end) bounds of a segment; open segments end at now."""
    start = _parse_datetime(trip.get(TRIP_START))
    if start is None:
        return None
    raw_end = trip.get(TRIP_END)
    if raw_end is None:
        return start, now
    end = _parse_datetime(raw_end)
    if end is None:
        return None
    return start, end


def iter_marked_dates(trips: list[dict], now: datetime) -> Iterable[date]:
    """Yield each calendar day covered by any segment, deduplicated."""
    seen: set[date] = set()
    for trip in trips:
        bounds = _segment_bounds(trip, now)
        if bounds is None:
            continue
        current = bounds[0].date()
        last = bounds[1].date()
        while current <= last:
            if current not in seen:
                seen.add(current)
                yield current
            current += timedelta(days=1)


def _trip_judged_days(trip: dict, now: datetime, judge_hour: int) -> set[date]:
    """Return the business days a segment claims via decision points.

    The decision point is ``judge_hour``:00 local wall clock in the
    timezone of ``now`` (the configured HA zone — the same mechanism as
    _day_bounds, so a DST transition never shifts it). A point strictly
    inside the segment (start < point < end) marks its own calendar day
    as one business day: a same-day round trip covers no point (a plain
    outing), while every overnight segment crosses at least one.
    """
    bounds = _segment_bounds(trip, now)
    if bounds is None:
        return set()
    start, end = bounds
    days: set[date] = set()
    day = _local_date(start, now.tzinfo)
    while True:
        point = datetime.combine(day, time(judge_hour), tzinfo=now.tzinfo)
        if point >= end:
            break
        if point > start:
            days.add(day)
        day += timedelta(days=1)
    return days


def trip_judged_day_count(trip: dict, now: datetime, judge_hour: int) -> int:
    """Return the number of business days a segment claims."""
    return len(_trip_judged_days(trip, now, judge_hour))


def hours_by_day(data: dict, now: datetime) -> dict[date, float]:
    """Return the away hours per calendar day over ALL segments.

    Heatmap source: every segment contributes (groceries and business
    trips alike), an open segment counts through ``now``. Day bounds
    reuse the _day_bounds DST mechanism (the timezone of ``now``, never
    the offsets stored inside segments), so a transition day legitimately
    sums to 25/23 real hours. Values are rounded to 2 decimals.

    shortcut: judge_hour=0 makes an all-day backfill segment
    ([00:00, 23:59:59.999999]) claim no business day (its 00:00 point
    equals the segment start); upgrade if a 0:00 judge point is ever
    actually configured.
    """
    seconds: dict[date, float] = {}
    for trip in data.get(DATA_TRIPS, []):
        bounds = _segment_bounds(trip, now)
        if bounds is None:
            continue
        start, end = bounds
        day = _local_date(start, now.tzinfo)
        last = _local_date(end, now.tzinfo)
        while day <= last:
            day_start, day_end = _day_bounds(day, now.tzinfo)
            lo = max(start, day_start)
            hi = min(end, day_end)
            if hi > lo:
                # Aware SUBTRACTION follows the WALL CLOCK when both sides
                # share the zone object (py3.10 measured: a fall-back day
                # comes out 24h, a fold pair subtracts to 0). .timestamp()
                # is the POSIX epoch seconds — absolute time, immune to
                # tzinfo identity — so away hours measure REAL elapsed
                # time and DST days sum to the true 25/23 hours.
                seconds[day] = seconds.get(day, 0.0) + hi.timestamp() - lo.timestamp()
            day += timedelta(days=1)
    return {day: round(total / 3600, 2) for day, total in seconds.items()}


def hours_by_year(data: dict, now: datetime) -> dict[int, float]:
    """Return the away hours per year over ALL segments (stat-card source)."""
    totals: dict[int, float] = {}
    for day, val in hours_by_day(data, now).items():
        totals[day.year] = totals.get(day.year, 0.0) + val
    return {year: round(val, 2) for year, val in totals.items()}


def days_by_year(data: dict, now: datetime, judge_hour: int) -> dict[int, int]:
    """Return business days per year (decision-point days), read-time derived."""
    counts: dict[int, int] = {}
    for trip in data.get(DATA_TRIPS, []):
        for day in _trip_judged_days(trip, now, judge_hour):
            counts[day.year] = counts.get(day.year, 0) + 1
    return counts


def days_by_month(
    data: dict, now: datetime, judge_hour: int, year: int
) -> dict[int, int]:
    """Return business days per month of the given year."""
    counts: dict[int, int] = {}
    for trip in data.get(DATA_TRIPS, []):
        for day in _trip_judged_days(trip, now, judge_hour):
            if day.year == year:
                counts[day.month] = counts.get(day.month, 0) + 1
    return counts


def trip_count(data: dict, now: datetime, judge_hour: int) -> int:
    """Return the number of BUSINESS trips: segments crossing a point.

    Every segment is recorded (all away time), but only segments that
    cross the decision point count as business trips — a same-day round
    trip stays a plain outing.
    """
    return sum(
        1
        for trip in data.get(DATA_TRIPS, [])
        if _trip_judged_days(trip, now, judge_hour)
    )


def trips_per_year(data: dict, now: datetime, judge_hour: int) -> dict[int, int]:
    """Return business trips per year, attributed to the LOCAL start year.

    The attribution year is the segment start's wall-calendar year in
    the configured zone (F-615) — the same day attribution days_by_year
    uses, so a trip can never be counted in a year that has no other
    data and no nav entry.
    """
    counts: dict[int, int] = {}
    for trip in data.get(DATA_TRIPS, []):
        if not _trip_judged_days(trip, now, judge_hour):
            continue
        start = _parse_datetime(trip.get(TRIP_START))
        if start is not None:
            start_day = _local_date(start, now.tzinfo)
            counts[start_day.year] = counts.get(start_day.year, 0) + 1
    return counts


def trip_day_count(trip: dict, now: datetime) -> int:
    """Return the number of days covered by a single segment."""
    bounds = _segment_bounds(trip, now)
    if bounds is None:
        return 0
    return (bounds[1].date() - bounds[0].date()).days + 1


def longest_trip(data: dict, now: datetime, judge_hour: int) -> dict | None:
    """Return the business trip claiming the most business days, or None.

    Only segments crossing a decision point qualify (plain outings are
    invisible here); length is measured in business days via
    trip_judged_day_count — the same measure the sensors and the payload
    use for ``longest.days``.
    """
    best: dict | None = None
    best_days = 0
    for trip in data.get(DATA_TRIPS, []):
        days = len(_trip_judged_days(trip, now, judge_hour))
        if days > best_days:
            best_days = days
            best = trip
    return best


def open_trip(data: dict) -> dict | None:
    """Return the currently open segment, or None."""
    for trip in data.get(DATA_TRIPS, []):
        if trip.get(TRIP_END) is None:
            return trip
    return None


def current_trip_day_n(data: dict, now: datetime) -> int | None:
    """Return the 1-based day number of the open trip, or None."""
    trip = open_trip(data)
    if trip is None:
        return None
    start = _parse_datetime(trip.get(TRIP_START))
    if start is None:
        return None
    return (now.date() - _local_date(start, now.tzinfo)).days + 1


def start_open_trip(data: dict, now: datetime) -> bool:
    """Open a new trip segment. Return False if one is already open."""
    if open_trip(data) is not None:
        return False
    data.setdefault(DATA_TRIPS, []).append(
        {TRIP_START: now.isoformat(), TRIP_END: None}
    )
    return True


def close_open_trip(data: dict, now: datetime) -> bool:
    """Close the open segment. Return False if no segment is open."""
    trip = open_trip(data)
    if trip is None:
        return False
    start = _parse_datetime(trip.get(TRIP_START))
    if start is not None and now < start:
        _LOGGER.warning(
            "trip_count: back time %s before start %s, clamped",
            now.isoformat(),
            start.isoformat(),
        )
        now = start
    trip[TRIP_END] = now.isoformat()
    return True


def _start_date(trip: dict, tz: tzinfo | None) -> date | None:
    """Return the segment start's wall-calendar date in ``tz``."""
    start = _parse_datetime(trip.get(TRIP_START))
    return _local_date(start, tz) if start is not None else None


def _end_date(trip: dict, tz: tzinfo | None) -> date | None:
    """Return the closed segment end's wall-calendar date in ``tz``."""
    end = _parse_datetime(trip.get(TRIP_END))
    return _local_date(end, tz) if end is not None else None


def mark_day(data: dict, day: date, now: datetime) -> bool:
    """Mark a calendar day as away (backfill for a missed button press).

    Adjacent segments are extended or merged so that consecutive marked days
    stay a single trip. Returns True when storage changed.
    """
    if day > now.date():
        raise FutureDayError("cannot mark a day in the future")
    trips = data.setdefault(DATA_TRIPS, [])
    tz = now.tzinfo
    # "Already covered" must ask the SAME question the panel asks: the
    # day's away hours rounded to 2 decimals — hours_by_day's exact
    # recipe. The old date-interval check also refused days whose only
    # coverage rounds to 0.00h (tolerance-clamped zero-length segments,
    # segments ending seconds after midnight): the panel showed them
    # grey, offered mark_day, and the click silently did nothing — the
    # day was permanently unmarkable (F-639).
    day_start, day_end = _day_bounds(day, now.tzinfo)
    covered = 0.0
    for trip in trips:
        bounds = _segment_bounds(trip, now)
        if bounds is None:
            continue
        lo = max(bounds[0], day_start)
        hi = min(bounds[1], day_end)
        if hi > lo:
            covered += hi.timestamp() - lo.timestamp()
    if round(covered / 3600, 2) > 0:
        return False
    # Backfilling today must never write a future end: ``now`` is the upper
    # bound, so the next normalize_trips run does not clamp our own write.
    day_end = min(day_end, now)
    prev = None
    nxt = None
    for trip in trips:
        if trip.get(TRIP_END) is not None and _end_date(trip, tz) == day - timedelta(
            days=1
        ):
            prev = trip
        # Pick the earliest start among the day+1 segments: pulling a later
        # same-day start back to day 00:00 would swallow an earlier
        # same-day segment and shift the trip count across a restart.
        if _start_date(trip, tz) == day + timedelta(days=1) and (
            nxt is None or _start_key(trip) < _start_key(nxt)
        ):
            nxt = trip
    if prev is not None and nxt is not None:
        prev[TRIP_END] = nxt[TRIP_END]
        trips.remove(nxt)
    elif prev is not None:
        prev[TRIP_END] = day_end.isoformat()
    elif nxt is not None:
        nxt[TRIP_START] = day_start.isoformat()
    else:
        trips.append({TRIP_START: day_start.isoformat(), TRIP_END: day_end.isoformat()})
    _sort_trips(trips)
    return True


def undo_day(data: dict, day: date, now: datetime) -> bool:
    """Remove the away-day mark for a calendar day.

    Days inside the currently open trip are refused (press back first).
    Returns True when storage changed, False when the day was not covered by
    any closed segment. Day bounds are built in the timezone of ``now``
    (the configured HA zone), never from the fixed offset stored inside
    a segment: around a DST transition those two disagree.
    """
    if day > now.date():
        raise FutureDayError("cannot undo a day in the future")
    trips = data.setdefault(DATA_TRIPS, [])
    tz = now.tzinfo
    current = open_trip(data)
    if current is not None:
        start = _parse_datetime(current[TRIP_START])
        if start is not None and _local_date(start, tz) <= day <= now.date():
            raise OpenTripDayError("day is inside the currently open trip")
    changed = False
    for trip in list(trips):
        start = _parse_datetime(trip.get(TRIP_START))
        end = _parse_datetime(trip.get(TRIP_END))
        if (
            start is None
            or end is None
            or not _local_date(start, tz) <= day <= _local_date(end, tz)
        ):
            continue
        start_day = _local_date(start, tz)
        end_day = _local_date(end, tz)
        if start_day == end_day:
            trips.remove(trip)
        elif start_day == day:
            trip[TRIP_START] = _day_bounds(day + timedelta(days=1), now.tzinfo)[
                0
            ].isoformat()
        elif end_day == day:
            trip[TRIP_END] = _day_bounds(day - timedelta(days=1), now.tzinfo)[
                1
            ].isoformat()
        else:
            trip[TRIP_END] = _day_bounds(day - timedelta(days=1), now.tzinfo)[
                1
            ].isoformat()
            trips.append(
                {
                    TRIP_START: _day_bounds(day + timedelta(days=1), now.tzinfo)[
                        0
                    ].isoformat(),
                    TRIP_END: end.isoformat(),
                }
            )
        changed = True
    if changed:
        _sort_trips(trips)
    return changed
