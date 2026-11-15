"""Unit tests for the segment model logic of the trip_count integration."""

import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest
from logic import (
    DATA_TRIPS,
    TRIP_END,
    TRIP_START,
    FutureDayError,
    OpenTripDayError,
    close_open_trip,
    current_trip_day_n,
    days_by_month,
    days_by_year,
    longest_trip,
    mark_day,
    normalize_trips,
    open_trip,
    start_open_trip,
    trip_count,
    trip_day_count,
    trips_per_year,
    undo_day,
)

TZ = timezone(timedelta(hours=8))


def dt(year, month, day, hour=0, minute=0, second=0, microsecond=0):
    """Build an aware datetime in the test timezone."""
    return datetime(year, month, day, hour, minute, second, microsecond, tzinfo=TZ)


def seg(start, end=None):
    """Build a canonical segment dict from aware datetimes."""
    return {
        TRIP_START: start.isoformat(),
        TRIP_END: end.isoformat() if end is not None else None,
    }


def test_same_day_round_trip_counts_one_day():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 10), dt(2026, 8, 31, 20))]}
    assert days_by_year(data, dt(2026, 8, 31, 22)) == {2026: 1}


def test_multi_day_trip_counts_each_day():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 23), dt(2026, 9, 2, 20))]}
    assert days_by_year(data, dt(2026, 9, 2, 22)) == {2026: 3}


def test_cross_year_attribution():
    data = {DATA_TRIPS: [seg(dt(2026, 12, 30, 10), dt(2027, 1, 2, 20))]}
    assert days_by_year(data, dt(2027, 1, 2, 22)) == {2026: 2, 2027: 2}


def test_open_segment_marks_through_today():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 30, 9))]}
    assert open_trip(data) is not None
    assert days_by_year(data, dt(2026, 9, 1, 8)) == {2026: 3}
    assert current_trip_day_n(data, dt(2026, 9, 1, 8)) == 3


def test_days_by_month():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 10), dt(2026, 9, 1, 20))]}
    assert days_by_month(data, dt(2026, 9, 2, 8), 2026) == {8: 1, 9: 1}
    assert days_by_month(data, dt(2026, 9, 2, 8), 2025) == {}


def test_trip_count_and_trips_per_year():
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 1, 5), dt(2026, 1, 7)),
            seg(dt(2026, 12, 30), dt(2027, 1, 1)),
        ]
    }
    assert trip_count(data) == 2
    assert trips_per_year(data) == {2026: 2}


def test_longest_trip_and_day_count():
    now = dt(2026, 3, 7)
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 1, 5), dt(2026, 1, 7)),
            seg(dt(2026, 3, 1), dt(2026, 3, 6)),
        ]
    }
    best = longest_trip(data, now)
    assert best is not None
    assert trip_day_count(best, now) == 6
    assert longest_trip({DATA_TRIPS: []}, now) is None


def test_start_and_close_open_trip():
    data = {DATA_TRIPS: []}
    assert start_open_trip(data, dt(2026, 8, 31, 8)) is True
    assert open_trip(data) is not None
    assert start_open_trip(data, dt(2026, 8, 31, 9)) is False
    assert close_open_trip(data, dt(2026, 9, 2, 18)) is True
    assert open_trip(data) is None
    assert close_open_trip(data, dt(2026, 9, 2, 19)) is False
    assert days_by_year(data, dt(2026, 9, 2, 20)) == {2026: 3}


def test_close_before_start_is_clamped_to_start():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 8))]}
    assert close_open_trip(data, dt(2026, 8, 30, 8)) is True
    assert data[DATA_TRIPS][0][TRIP_END] == dt(2026, 8, 31, 8).isoformat()


def test_mark_day_inserts_single_day_segment():
    data = {DATA_TRIPS: []}
    assert mark_day(data, date(2026, 8, 25), dt(2026, 8, 31, 12)) is True
    assert len(data[DATA_TRIPS]) == 1
    assert days_by_year(data, dt(2026, 8, 31, 12)) == {2026: 1}
    assert mark_day(data, date(2026, 8, 25), dt(2026, 8, 31, 12)) is False


def test_mark_day_merges_adjacent_closed_segments():
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 24, 8), dt(2026, 8, 24, 20)),
            seg(dt(2026, 8, 26, 9), dt(2026, 8, 26, 18)),
        ]
    }
    assert mark_day(data, date(2026, 8, 25), dt(2026, 8, 26, 23)) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trip_day_count(trips[0], dt(2026, 8, 26, 23)) == 3


def test_mark_day_extends_open_trip_backward():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 27, 8))]}
    assert mark_day(data, date(2026, 8, 26), dt(2026, 8, 27, 20)) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trips[0][TRIP_END] is None
    assert trips[0][TRIP_START] == dt(2026, 8, 26, 0).isoformat()
    assert mark_day(data, date(2026, 8, 25), dt(2026, 8, 27, 21)) is True
    assert len(trips) == 1
    assert trips[0][TRIP_START] == dt(2026, 8, 25, 0).isoformat()


def test_mark_day_future_raises():
    data = {DATA_TRIPS: []}
    with pytest.raises(ValueError):
        mark_day(data, date(2026, 9, 1), dt(2026, 8, 31, 12))


def test_undo_day_removes_single_day_segment():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 25, 0), dt(2026, 8, 25, 23, 59))]}
    assert undo_day(data, date(2026, 8, 25), dt(2026, 8, 26, 8)) is True
    assert data[DATA_TRIPS] == []


def test_undo_day_shrinks_segment_edges():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 24, 8), dt(2026, 8, 26, 20))]}
    assert undo_day(data, date(2026, 8, 24), dt(2026, 8, 26, 22)) is True
    assert data[DATA_TRIPS][0][TRIP_START] == dt(2026, 8, 25, 0).isoformat()
    assert undo_day(data, date(2026, 8, 26), dt(2026, 8, 26, 23)) is True
    assert (
        data[DATA_TRIPS][0][TRIP_END] == dt(2026, 8, 25, 23, 59, 59, 999999).isoformat()
    )


def test_undo_day_splits_middle_day():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 24, 8), dt(2026, 8, 28, 20))]}
    assert undo_day(data, date(2026, 8, 26), dt(2026, 8, 28, 22)) is True
    trips = data[DATA_TRIPS]
    now = dt(2026, 8, 28, 23)
    assert len(trips) == 2
    assert trip_day_count(trips[0], now) == 2
    assert trip_day_count(trips[1], now) == 2


def test_undo_day_uncovered_is_noop():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 24, 8), dt(2026, 8, 24, 20))]}
    assert undo_day(data, date(2026, 8, 26), dt(2026, 8, 26, 8)) is False


def test_undo_day_inside_open_trip_raises():
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 20, 8), dt(2026, 8, 21, 20)),
            seg(dt(2026, 8, 25, 8)),
        ]
    }
    with pytest.raises(ValueError):
        undo_day(data, date(2026, 8, 25), dt(2026, 8, 26, 8))
    with pytest.raises(ValueError):
        undo_day(data, date(2026, 8, 26), dt(2026, 8, 26, 8))
    assert undo_day(data, date(2026, 8, 20), dt(2026, 8, 26, 8)) is True


def test_undo_day_future_raises():
    data = {DATA_TRIPS: []}
    with pytest.raises(ValueError):
        undo_day(data, date(2026, 9, 1), dt(2026, 8, 31, 12))


def test_normalize_creates_missing_trips_key():
    data = {}
    assert normalize_trips(data, dt(2026, 8, 31, 12)) is True
    assert data[DATA_TRIPS] == []


def test_normalize_resets_non_list():
    data = {DATA_TRIPS: "junk"}
    assert normalize_trips(data, dt(2026, 8, 31, 12)) is True
    assert data[DATA_TRIPS] == []


def test_normalize_drops_malformed_entries():
    data = {
        DATA_TRIPS: [
            {TRIP_START: "not-a-date", TRIP_END: None},
            {TRIP_START: dt(2026, 8, 25, 8).isoformat(), TRIP_END: "oops"},
            {
                TRIP_START: dt(2026, 8, 25, 8).isoformat(),
                TRIP_END: dt(2026, 8, 24, 8).isoformat(),
            },
            "junk-string",
            seg(dt(2026, 8, 26, 8), dt(2026, 8, 27, 8)),
        ]
    }
    assert normalize_trips(data, dt(2026, 8, 28, 8)) is True
    assert data[DATA_TRIPS] == [seg(dt(2026, 8, 26, 8), dt(2026, 8, 27, 8))]


def test_normalize_keeps_single_earliest_open():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 27, 8)), seg(dt(2026, 8, 28, 9))]}
    assert normalize_trips(data, dt(2026, 8, 29, 8)) is True
    assert len(data[DATA_TRIPS]) == 1
    assert data[DATA_TRIPS][0][TRIP_START] == dt(2026, 8, 27, 8).isoformat()


def test_normalize_merges_overlapping_same_day_segments():
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 26, 0), dt(2026, 8, 26, 23, 59, 59, 999999)),
            seg(dt(2026, 8, 26, 18)),
        ]
    }
    assert normalize_trips(data, dt(2026, 8, 27, 8)) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trips[0][TRIP_END] is None
    assert trips[0][TRIP_START] == dt(2026, 8, 26, 0).isoformat()


def test_normalize_keeps_adjacent_segments_separate():
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 25, 8), dt(2026, 8, 25, 23)),
            seg(dt(2026, 8, 26, 7), dt(2026, 8, 26, 20)),
        ]
    }
    assert normalize_trips(data, dt(2026, 8, 26, 22)) is False
    assert len(data[DATA_TRIPS]) == 2


def test_normalize_sorts_unordered_segments():
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 27, 8), dt(2026, 8, 27, 20)),
            seg(dt(2026, 8, 25, 8), dt(2026, 8, 25, 20)),
        ]
    }
    assert normalize_trips(data, dt(2026, 8, 28, 8)) is True
    assert data[DATA_TRIPS][0][TRIP_START] == dt(2026, 8, 25, 8).isoformat()


def test_normalize_clamps_future_end():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 25, 8), dt(2026, 12, 1, 8))]}
    assert normalize_trips(data, dt(2026, 8, 26, 8)) is True
    assert data[DATA_TRIPS][0][TRIP_END] == dt(2026, 8, 26, 8).isoformat()


def test_storage_roundtrip_flow():
    data = {}
    assert normalize_trips(data, dt(2026, 8, 25, 6)) is True
    assert start_open_trip(data, dt(2026, 8, 25, 7))
    assert close_open_trip(data, dt(2026, 8, 27, 19))
    assert start_open_trip(data, dt(2026, 9, 1, 6))
    assert days_by_year(data, dt(2026, 9, 1, 7)) == {2026: 4}
    assert normalize_trips(data, dt(2026, 9, 1, 7)) is False


def test_normalize_keeps_same_day_disjoint_segments_separate():
    """Two disjoint same-day segments are two trips; a restart must not merge them."""
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 31, 8), dt(2026, 8, 31, 12)),
            seg(dt(2026, 8, 31, 15)),
        ]
    }
    assert normalize_trips(data, dt(2026, 9, 1, 8)) is False
    assert trip_count(data) == 2
    # The still-open segment covers through now: 8/31 plus today.
    assert days_by_year(data, dt(2026, 9, 1, 8)) == {2026: 2}


def test_normalize_contained_segment_keeps_outer_end():
    """A contained segment must not truncate the tail of the covering segment."""
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 1, 8), dt(2026, 8, 31, 8)),
            seg(dt(2026, 8, 5, 8), dt(2026, 8, 6, 8)),
        ]
    }
    assert normalize_trips(data, dt(2026, 9, 1, 8)) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trips[0][TRIP_END] == dt(2026, 8, 31, 8).isoformat()


def test_normalize_clamps_near_future_start_closed():
    """A closed segment starting within the tolerance is clamped, kept.

    Updated nail for R3 #6 / trip-viz-124 R1 #3: the R3 fix clamped the
    end but dropped any future start; the R1-fix batch replaces the
    unconditional drop with a tolerance, so a slightly-future start (a
    clock behind real time, e.g. after a VM snapshot rollback) keeps the
    segment: start clamped to now, end pinned to now, end >= start never
    violated (a regression back to the R3 #6 end<start shape stays red).
    """
    now = dt(2026, 8, 31, 10)
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 23), dt(2026, 9, 1, 18))]}
    assert normalize_trips(data, now) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trips[0][TRIP_START] == now.isoformat()
    assert trips[0][TRIP_END] == now.isoformat()
    assert days_by_year(data, now) == {2026: 1}


def test_normalize_drops_beyond_tolerance_start_closed(caplog):
    """A closed start beyond the tolerance is dropped with an ERROR log.

    Nail for trip-viz-124 R1 #3: the drop is irreversible data loss, so
    it must not downgrade to a warning nobody sees.
    """
    now = dt(2026, 8, 31, 10)
    data = {DATA_TRIPS: [seg(dt(2026, 9, 1, 11), dt(2026, 9, 3, 20))]}
    with caplog.at_level(logging.ERROR):
        assert normalize_trips(data, now) is True
    assert data[DATA_TRIPS] == []
    assert days_by_year(data, now) == {}
    assert any(
        rec.levelno == logging.ERROR and "dropping segment" in rec.message
        for rec in caplog.records
    )


def test_undo_day_dst_boundary_uses_configured_zone():
    """undo_day day bounds follow the configured zone, not stored offsets.

    Nail for R3 #7: across the America/New_York 2026-11-01 fall-back a
    split start written with the pre-transition fixed offset covers the
    undone day again in local wall-clock time.
    """
    try:
        ny = ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        pytest.skip("tz database not available")
    now = datetime(2026, 11, 4, 12, 0, tzinfo=ny)
    data = {
        DATA_TRIPS: [
            {
                TRIP_START: "2026-10-30T09:00:00-04:00",
                TRIP_END: "2026-11-03T18:00:00-05:00",
            }
        ]
    }
    assert undo_day(data, date(2026, 11, 2), now) is True
    # No remaining segment may intersect NY-local 11-02 [00:00, 24:00).
    day_start = datetime(2026, 11, 2, 0, 0, tzinfo=ny)
    day_end = datetime(2026, 11, 3, 0, 0, tzinfo=ny)
    for trip in data[DATA_TRIPS]:
        seg_start = datetime.fromisoformat(trip[TRIP_START])
        seg_end = datetime.fromisoformat(trip[TRIP_END])
        assert seg_start >= day_end or seg_end <= day_start, trip


def test_mark_day_pullback_keeps_same_day_segments_disjoint():
    """Marking the day before two same-day segments pulls back the earliest.

    Nail for R3 #8: pulling back the latest start instead swallowed the
    earlier same-day segment; the next restart merged the overlap and
    the trip count drifted from 2 to 1.
    """
    now = dt(2026, 8, 26, 23)
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 26, 8), dt(2026, 8, 26, 12)),
            seg(dt(2026, 8, 26, 15), dt(2026, 8, 26, 18)),
        ]
    }
    assert mark_day(data, date(2026, 8, 25), now) is True
    # The pulled-back segment must stay disjoint from the other one, so
    # a restart cannot merge them and shift the trip count.
    assert normalize_trips(data, now) is False
    assert trip_count(data) == 2


def test_mark_day_today_end_never_future():
    """Backfilling today must not write a future end normalize would clamp."""
    now = dt(2026, 8, 31, 12)
    data = {DATA_TRIPS: []}
    assert mark_day(data, date(2026, 8, 31), now) is True
    end = datetime.fromisoformat(data[DATA_TRIPS][0][TRIP_END])
    assert end <= now
    assert normalize_trips(data, now) is False


def test_normalize_repairs_naive_timestamps_with_local_tz():
    """Hand-edited naive timestamps are repaired instead of crashing setup."""
    data = {
        DATA_TRIPS: [
            {"start": "2026-08-25T08:00:00", "end": "2026-08-25T20:00:00"},
            {"start": "2026-08-26T07:00:00", "end": "2026-08-26T20:00:00"},
        ]
    }
    assert normalize_trips(data, dt(2026, 8, 28, 8)) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 2
    for trip in trips:
        parsed = datetime.fromisoformat(trip[TRIP_START])
        assert parsed.tzinfo is not None
    assert days_by_year(data, dt(2026, 8, 28, 8)) == {2026: 2}


def test_day_validation_errors_are_typed():
    """The service layer maps these to translation keys via their exact type."""
    with pytest.raises(FutureDayError):
        mark_day({DATA_TRIPS: []}, date(2026, 9, 1), dt(2026, 8, 31, 12))
    with pytest.raises(OpenTripDayError):
        undo_day(
            {DATA_TRIPS: [seg(dt(2026, 8, 25, 8))]},
            date(2026, 8, 26),
            dt(2026, 8, 26, 8),
        )


def test_normalize_clamps_near_future_start_open_segment():
    """An OPEN segment starting within the tolerance survives (clamped).

    Updated nail for R4 #1 (F-508) / trip-viz-124 R1 #3: F-508 made the
    guard cover open segments too, but the unconditional drop deleted
    the user's CURRENT trip on a skewed clock (binary sensor silently
    off, no way back). Within the tolerance the open segment is clamped
    to now and stays open; beyond it the drop stays (nail below).
    """
    now = dt(2026, 8, 31, 10)
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 23))]}
    assert normalize_trips(data, now) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trips[0][TRIP_START] == now.isoformat()
    assert trips[0][TRIP_END] is None
    assert open_trip(data) is not None
    assert days_by_year(data, now) == {2026: 1}


def test_normalize_drops_beyond_tolerance_start_open_segment(caplog):
    """An OPEN start beyond the tolerance is dropped with an ERROR log."""
    now = dt(2026, 8, 31, 10)
    data = {DATA_TRIPS: [seg(dt(2026, 9, 1, 12))]}
    with caplog.at_level(logging.ERROR):
        assert normalize_trips(data, now) is True
    assert data[DATA_TRIPS] == []
    assert open_trip(data) is None
    assert days_by_year(data, now) == {}
    assert any(
        rec.levelno == logging.ERROR and "dropping segment" in rec.message
        for rec in caplog.records
    )


def test_undo_day_dst_start_edge_uses_configured_zone():
    """undo_day on the START day of a DST-straddling segment stays exact.

    Nail for R4 #3 (F-510): the DST nail only covered the split branch.
    With the stored fixed offset (-04:00) the rewritten start used to
    become 11-02T00:00-04:00 == 11-01 23:00 local NY, leaving the undone
    day's last hour still covered.
    """
    try:
        ny = ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        pytest.skip("tz database not available")
    now = datetime(2026, 11, 4, 12, 0, tzinfo=ny)
    data = {
        DATA_TRIPS: [
            {
                TRIP_START: "2026-10-30T09:00:00-04:00",
                TRIP_END: "2026-11-03T18:00:00-05:00",
            }
        ]
    }
    assert undo_day(data, date(2026, 11, 1), now) is True
    # No remaining segment may intersect NY-local 11-01 [00:00, 24:00).
    day_start = datetime(2026, 11, 1, 0, 0, tzinfo=ny)
    day_end = datetime(2026, 11, 2, 0, 0, tzinfo=ny)
    for trip in data[DATA_TRIPS]:
        seg_start = datetime.fromisoformat(trip[TRIP_START])
        seg_end = datetime.fromisoformat(trip[TRIP_END])
        assert seg_start >= day_end or seg_end <= day_start, trip


def test_normalize_collapses_clamped_duplicates(caplog):
    """Two tolerance-clamped starts collapse to ONE trip, not two.

    Nail for trip-viz-124 R2 #5: both starts inside the 24h tolerance are
    clamped to now, producing identical zero-length [now, now] segments;
    without the collapse merge the trip count silently grew by one per
    clamped duplicate (days stayed correct via date dedup,
    trips_per_year did not) and nothing logged the inflation. Real
    back-to-back segments are never clamped and stay two trips
    (test_normalize_keeps_adjacent_segments_separate must stay green).
    """
    now = dt(2026, 8, 31, 10)
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 31, 23), dt(2026, 9, 1, 18)),
            seg(dt(2026, 8, 31, 23, 30), dt(2026, 9, 1, 12)),
        ]
    }
    with caplog.at_level(logging.WARNING):
        assert normalize_trips(data, now) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trips[0][TRIP_START] == now.isoformat()
    assert trips[0][TRIP_END] == now.isoformat()
    assert trip_count(data) == 1
    assert trips_per_year(data) == {2026: 1}
    assert days_by_year(data, now) == {2026: 1}
    assert any(
        rec.levelno == logging.WARNING and "collapsing duplicate" in rec.message
        for rec in caplog.records
    )


def test_normalize_merges_open_clamped_tail(caplog):
    """An OPEN clamped tail merges into the previous segment, never drops.

    Nail for trip-viz-124 R3 #2: the R2 #5 collapse branch fired on any
    clamped-to-now start == last_end == now, including the LIVE open
    segment. Under a clock rollback (the exact 24h-tolerance scenario the
    tolerance exists for) the only open trip was silently deleted and
    changed=True wrote the loss back to .storage — irreversible (F-508
    family). The open tail must reopen the previous segment's end
    instead; only closed zero-length duplicates collapse.
    """
    now = dt(2026, 8, 31, 8)
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 31, 7), dt(2026, 8, 31, 9)),
            seg(dt(2026, 8, 31, 9, 30)),
        ]
    }
    with caplog.at_level(logging.WARNING):
        assert normalize_trips(data, now) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trips[0][TRIP_START] == dt(2026, 8, 31, 7).isoformat()
    assert trips[0][TRIP_END] is None
    assert open_trip(data) is not None
    assert any(
        rec.levelno == logging.WARNING and "merging open" in rec.message
        for rec in caplog.records
    )
