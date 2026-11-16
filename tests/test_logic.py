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
    hours_by_day,
    longest_trip,
    mark_day,
    normalize_trips,
    open_trip,
    start_open_trip,
    trip_count,
    trip_day_count,
    trip_judged_day_count,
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


def test_same_day_round_trip_is_a_plain_outing():
    """A same-day round trip crosses no point: no business day.

    Two-layer nail (plan decision #6): it still shows in the heatmap —
    hours_by_day counts the away hours of EVERY segment.
    """
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 10), dt(2026, 8, 31, 20))]}
    assert days_by_year(data, dt(2026, 8, 31, 22), 4) == {}
    assert trip_count(data, dt(2026, 8, 31, 22), 4) == 0
    assert hours_by_day(data, dt(2026, 8, 31, 22)) == {date(2026, 8, 31): 10.0}


def test_multi_day_trip_counts_decision_point_days():
    """Business days = the decision-point days a segment covers.

    [8/31 23:00, 9/2 20:00] crosses the 9/1 and 9/2 04:00 points (the
    8/31 point precedes the start) — 2 business days — while the away
    hours split across three calendar days (cross-day segment nail).
    """
    now = dt(2026, 9, 2, 22)
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 23), dt(2026, 9, 2, 20))]}
    assert days_by_year(data, now, 4) == {2026: 2}
    assert trip_count(data, now, 4) == 1
    assert hours_by_day(data, now) == {
        date(2026, 8, 31): 1.0,
        date(2026, 9, 1): 24.0,
        date(2026, 9, 2): 20.0,
    }


def test_cross_year_attribution():
    """Points 12/31 (2026) and 1/1+1/2 (2027) split across years."""
    data = {DATA_TRIPS: [seg(dt(2026, 12, 30, 10), dt(2027, 1, 2, 20))]}
    assert days_by_year(data, dt(2027, 1, 2, 22), 4) == {2026: 1, 2027: 2}


def test_open_segment_counts_through_now():
    """An open segment counts through now in BOTH layers."""
    now = dt(2026, 9, 1, 8)
    data = {DATA_TRIPS: [seg(dt(2026, 8, 30, 9))]}
    assert open_trip(data) is not None
    # Points 8/31 and 9/1 04:00 (the 8/30 point precedes the start).
    assert days_by_year(data, now, 4) == {2026: 2}
    assert current_trip_day_n(data, now) == 3
    assert hours_by_day(data, now) == {
        date(2026, 8, 30): 15.0,
        date(2026, 8, 31): 24.0,
        date(2026, 9, 1): 8.0,
    }


def test_days_by_month():
    now = dt(2026, 9, 2, 8)
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 10), dt(2026, 9, 1, 20))]}
    assert days_by_month(data, now, 4, 2026) == {9: 1}
    assert days_by_month(data, now, 4, 2025) == {}


def test_trip_count_and_trips_per_year():
    """Only point-crossing segments count; same-day outings stay out."""
    now = dt(2026, 12, 31)
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 1, 5), dt(2026, 1, 7)),
            seg(dt(2026, 12, 30), dt(2027, 1, 1)),
            # Same-day round trip: recorded, but not a business trip.
            seg(dt(2026, 3, 5, 10), dt(2026, 3, 5, 18)),
        ]
    }
    assert trip_count(data, now, 4) == 2
    assert trips_per_year(data, now, 4) == {2026: 2}


def test_longest_trip_and_day_count():
    """Longest = the business trip with the most business days."""
    now = dt(2026, 3, 7)
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 1, 5), dt(2026, 1, 7)),
            seg(dt(2026, 3, 1), dt(2026, 3, 6)),
        ]
    }
    best = longest_trip(data, now, 4)
    assert best is not None
    # [3/1 00:00, 3/6 00:00] covers the 3/1..3/5 points = 5 business days.
    assert trip_judged_day_count(best, now, 4) == 5
    assert longest_trip({DATA_TRIPS: []}, now, 4) is None


def test_start_and_close_open_trip():
    data = {DATA_TRIPS: []}
    assert start_open_trip(data, dt(2026, 8, 31, 8)) is True
    assert open_trip(data) is not None
    assert start_open_trip(data, dt(2026, 8, 31, 9)) is False
    assert close_open_trip(data, dt(2026, 9, 2, 18)) is True
    assert open_trip(data) is None
    assert close_open_trip(data, dt(2026, 9, 2, 19)) is False
    assert days_by_year(data, dt(2026, 9, 2, 20), 4) == {2026: 2}


def test_close_before_start_is_clamped_to_start():
    data = {DATA_TRIPS: [seg(dt(2026, 8, 31, 8))]}
    assert close_open_trip(data, dt(2026, 8, 30, 8)) is True
    assert data[DATA_TRIPS][0][TRIP_END] == dt(2026, 8, 31, 8).isoformat()


def test_mark_day_inserts_single_day_segment():
    data = {DATA_TRIPS: []}
    assert mark_day(data, date(2026, 8, 25), dt(2026, 8, 31, 12)) is True
    assert len(data[DATA_TRIPS]) == 1
    assert days_by_year(data, dt(2026, 8, 31, 12), 4) == {2026: 1}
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
    # [8/25 07:00, 8/27 19:00] claims 8/26+8/27; the 9/1 open segment's
    # 04:00 point precedes its 06:00 start.
    assert days_by_year(data, dt(2026, 9, 1, 7), 4) == {2026: 2}
    assert normalize_trips(data, dt(2026, 9, 1, 7)) is False


def test_normalize_keeps_same_day_disjoint_segments_separate():
    """Two disjoint same-day segments are two trips; a restart must not merge them."""
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 31, 8), dt(2026, 8, 31, 12)),
            seg(dt(2026, 8, 31, 15)),
        ]
    }
    now = dt(2026, 9, 1, 8)
    assert normalize_trips(data, now) is False
    # Only the open segment crosses a point (9/1 04:00).
    assert trip_count(data, now, 4) == 1
    assert days_by_year(data, now, 4) == {2026: 1}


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
    # Zero-length [now, now]: no point in [start, end), no business day.
    assert days_by_year(data, now, 4) == {}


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
    assert days_by_year(data, now, 4) == {}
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
    # a restart cannot merge them and shift the trip count. The merged
    # segment [8/24 08:00, 8/25 23:59:59.999999] crosses only the 8/25
    # point (the 8/26 one starts after its 04:00 point).
    assert normalize_trips(data, now) is False
    assert trip_count(data, now, 4) == 1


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
    # Two same-day segments (08:00-20:00, 07:00-20:00) start after the
    # 04:00 point: no business day, but the hours still record.
    assert days_by_year(data, dt(2026, 8, 28, 8), 4) == {}
    assert hours_by_day(data, dt(2026, 8, 28, 8)) == {
        date(2026, 8, 25): 12.0,
        date(2026, 8, 26): 13.0,
    }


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
    assert days_by_year(data, now, 4) == {}


def test_normalize_drops_beyond_tolerance_start_open_segment(caplog):
    """An OPEN start beyond the tolerance is dropped with an ERROR log."""
    now = dt(2026, 8, 31, 10)
    data = {DATA_TRIPS: [seg(dt(2026, 9, 1, 12))]}
    with caplog.at_level(logging.ERROR):
        assert normalize_trips(data, now) is True
    assert data[DATA_TRIPS] == []
    assert open_trip(data) is None
    assert days_by_year(data, now, 4) == {}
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
    # The collapsed survivor is zero-length [now, now]: still one
    # SEGMENT, but it claims no decision point and no business day.
    assert trip_count(data, now, 4) == 0
    assert trips_per_year(data, now, 4) == {}
    assert days_by_year(data, now, 4) == {}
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


def test_judge_hour_reconfiguration_changes_classification():
    """Nail: the decision point is options-configurable and re-judges.

    Same data, different judge_hour: 10:00-22:00 is a plain outing at
    4:00, a business trip at 12:00, plain again at 23:00; an overnight
    22:00-06:00 segment crosses a 23:00 point.
    """
    now = dt(2026, 8, 21, 12)
    day_trip = {DATA_TRIPS: [seg(dt(2026, 8, 20, 10), dt(2026, 8, 20, 22))]}
    assert trip_count(day_trip, now, 4) == 0
    assert trip_count(day_trip, now, 12) == 1
    assert days_by_year(day_trip, now, 12) == {2026: 1}
    assert trip_count(day_trip, now, 23) == 0
    overnight = {DATA_TRIPS: [seg(dt(2026, 8, 20, 22), dt(2026, 8, 21, 6))]}
    assert trip_count(overnight, now, 23) == 1
    assert days_by_year(overnight, now, 23) == {2026: 1}


def test_judged_point_half_open_range():
    """Boundary nail: the claimed range is [start, end) — three states.

    1. A point equal to the segment START claims its day (user ruling
       2026-11-16: the judge moment falling on the segment start is a
       crossing). 2. A point equal to END still claims nothing (the
       half-open storage representation is untouched). 3. judge_hour=0:
       an all-day backfill segment (mark_day's [00:00, 23:59:59.999999]
       shape) claims its own day — the 0:00 point equals the start.
    """
    now = dt(2026, 8, 21, 12)
    starts_at_point = {DATA_TRIPS: [seg(dt(2026, 8, 20, 4), dt(2026, 8, 21, 20))]}
    assert days_by_year(starts_at_point, now, 4) == {2026: 2}  # 8/20 + 8/21
    ends_at_point = {DATA_TRIPS: [seg(dt(2026, 8, 20, 2), dt(2026, 8, 21, 4))]}
    assert days_by_year(ends_at_point, now, 4) == {2026: 1}  # 8/20 only
    all_day_backfill = {
        DATA_TRIPS: [seg(dt(2026, 8, 20), dt(2026, 8, 20, 23, 59, 59, 999999))]
    }
    assert days_by_year(all_day_backfill, now, 0) == {2026: 1}
    assert trip_count(all_day_backfill, now, 0) == 1


def test_hours_by_day_merges_same_day_segments():
    """Two disjoint segments on one day sum their away hours."""
    now = dt(2026, 8, 26, 23)
    data = {
        DATA_TRIPS: [
            seg(dt(2026, 8, 26, 10), dt(2026, 8, 26, 12)),
            seg(dt(2026, 8, 26, 15), dt(2026, 8, 26, 18)),
        ]
    }
    assert hours_by_day(data, now) == {date(2026, 8, 26): 5.0}


def test_hours_by_day_dst_day_is_25_hours():
    """Day bounds follow the configured zone: fall-back day is 25h.

    Same mechanism nail as undo_day's DST tests (R3 #7): the NY-local
    11/1 fall-back day inside a spanning segment legitimately sums to
    25.0 hours — the _day_bounds(now.tzinfo) day bounds, not stored
    offsets, do the splitting.
    """
    try:
        ny = ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        pytest.skip("tz database not available")
    now = datetime(2026, 11, 2, 12, 0, tzinfo=ny)
    data = {
        DATA_TRIPS: [
            {
                TRIP_START: "2026-10-31T12:00:00-04:00",
                TRIP_END: "2026-11-02T12:00:00-05:00",
            }
        ]
    }
    hours = hours_by_day(data, now)
    assert hours[date(2026, 10, 31)] == 12.0
    assert hours[date(2026, 11, 1)] == 25.0
    assert hours[date(2026, 11, 2)] == 12.0


def test_hours_by_day_zero_length_segment_is_empty():
    """A zero-length segment contributes no hours anywhere."""
    now = dt(2026, 8, 31, 10)
    data = {DATA_TRIPS: [seg(now, now)]}
    assert hours_by_day(data, now) == {}


def test_hours_attribute_to_local_days_across_offsets():
    """A segment stored in another offset still lands on local days.

    Nail for F-583: the HA timezone changed after the segment was
    written (or a hand edit used another offset). The segment
    22:00-23:30 UTC is local 9/1 06:00-07:30 (+08:00); the old
    stored-offset start.date() scanned 8/31 and silently dropped the
    1.5 hours and the whole 9/1 key.
    """
    now = dt(2026, 9, 1, 10)
    data = {
        DATA_TRIPS: [
            {
                TRIP_START: "2026-08-31T22:00:00+00:00",
                TRIP_END: "2026-08-31T23:30:00+00:00",
            }
        ]
    }
    assert hours_by_day(data, now) == {date(2026, 9, 1): 1.5}
    # Local 06:00-07:30 crosses no 04:00 point: plain outing.
    assert days_by_year(data, now, 4) == {}
    assert trip_count(data, now, 4) == 0


def test_day_n_uses_local_date_across_offsets():
    """day_n counts from the LOCAL wall date of the open segment.

    The open segment starts 9/1 02:00 (+13:00 stored offset) = 8/31
    21:00 local (+08:00): the old stored-offset date difference gave
    day_n 0, the local date gives 1.
    """
    now = dt(2026, 8, 31, 21)
    data = {DATA_TRIPS: [{"start": "2026-09-01T02:00:00+13:00", "end": None}]}
    assert open_trip(data) is not None
    assert current_trip_day_n(data, now) == 1


def test_undo_day_matches_local_days_across_offsets():
    """undo matches coverage by LOCAL days, not stored-offset days.

    The segment 10:00-12:00 (-05:00) is local 8/31 23:00-9/1 01:00
    (+08:00): undoing local 9/1 must hit it — the old stored dates
    (8/31..8/31) rejected 9/1 and silently returned False, leaving an
    unremovable away day.
    """
    now = dt(2026, 9, 1, 10)
    data = {
        DATA_TRIPS: [
            {
                TRIP_START: "2026-08-31T10:00:00-05:00",
                TRIP_END: "2026-08-31T12:00:00-05:00",
            }
        ]
    }
    # Local attribution before the undo: two days share the segment.
    assert hours_by_day(data, now) == {
        date(2026, 8, 31): 1.0,
        date(2026, 9, 1): 1.0,
    }
    assert undo_day(data, date(2026, 9, 1), now) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    # The remaining segment must end at local 8/31 23:59:59.999999.
    end = datetime.fromisoformat(trips[0][TRIP_END])
    assert end.date() == date(2026, 8, 31)


def test_trips_per_year_uses_local_start_year():
    """trips_per_year attributes to the LOCAL start year (F-615).

    The segment 2025-12-31T20:00-05:00 -> 2026-01-02T10:00-05:00 is
    local (+08:00) 2026-01-01 09:00 -> 2026-01-02 23:00 with the 1/2
    04:00 point inside: days_by_year claims {2026: 1}, so the count
    must live in 2026 too — the old stored-offset start.year put it
    in 2025, a year with no hours and no nav entry.
    """
    now = dt(2026, 1, 2, 23)
    data = {
        DATA_TRIPS: [
            {
                TRIP_START: "2025-12-31T20:00:00-05:00",
                TRIP_END: "2026-01-02T10:00:00-05:00",
            }
        ]
    }
    assert days_by_year(data, now, 4) == {2026: 1}
    assert trip_count(data, now, 4) == 1
    assert trips_per_year(data, now, 4) == {2026: 1}
    assert hours_by_day(data, now) == {
        date(2026, 1, 1): 15.0,
        date(2026, 1, 2): 23.0,
    }


def test_mark_day_coverage_uses_local_days():
    """mark_day's overlap check asks LOCAL days (F-619, coverage side).

    The segment 8/24 12:00-22:00 (-05:00) is local 8/25 01:00-11:00:
    marking local 8/25 must be refused as already covered — the old
    stored dates (8/24..8/24) accepted it and created a duplicate
    segment.
    """
    now = dt(2026, 8, 25, 12)
    data = {
        DATA_TRIPS: [
            {
                TRIP_START: "2026-08-24T12:00:00-05:00",
                TRIP_END: "2026-08-24T22:00:00-05:00",
            }
        ]
    }
    assert mark_day(data, date(2026, 8, 25), now) is False
    assert len(data[DATA_TRIPS]) == 1


def test_mark_day_nxt_match_uses_local_days():
    """mark_day's next-segment match asks LOCAL days (F-619, nxt side).

    The open segment starts 8/28 01:00 (+13:00 stored) = local 8/27
    20:00: marking local 8/26 must pull its start back to 8/26 00:00
    as ONE segment — the old stored date 8/28 missed the match and
    created an orphan second segment.
    """
    now = dt(2026, 8, 26, 23)
    data = {DATA_TRIPS: [{"start": "2026-08-28T01:00:00+13:00", "end": None}]}
    assert mark_day(data, date(2026, 8, 26), now) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    assert trips[0][TRIP_END] is None
    assert datetime.fromisoformat(trips[0][TRIP_START]).date() == date(2026, 8, 26)


def test_mark_day_prev_match_uses_local_days():
    """mark_day's previous-segment match asks LOCAL days (F-619, prev).

    The closed segment ends 8/28 04:00 (+13:00 stored) = local 8/27
    23:00: marking local 8/28 must EXTEND this segment (prev match) —
    the old stored end date 8/28 missed the day-1 match and created
    an orphan second segment.
    """
    now = dt(2026, 8, 28, 12)
    data = {
        DATA_TRIPS: [
            {
                TRIP_START: "2026-08-27T20:00:00+13:00",
                TRIP_END: "2026-08-28T04:00:00+13:00",
            }
        ]
    }
    assert mark_day(data, date(2026, 8, 28), now) is True
    trips = data[DATA_TRIPS]
    assert len(trips) == 1
    end = datetime.fromisoformat(trips[0][TRIP_END])
    assert end.date() == date(2026, 8, 28)


def test_mark_day_not_blocked_by_zero_hour_days():
    """mark_day uses the HOURS threshold, not the date interval (F-639).

    Two supported shapes used to become permanent grey cells: a
    tolerance-clamped zero-length segment [now, now] and a segment
    ending 10 seconds after midnight (both round to 0.00h). The old
    date-interval check refused mark_day for those days while the
    panel offered it (hours showed 0) — the click silently did
    nothing and the day was unmarkable forever.
    """
    now = dt(2026, 8, 31, 10)
    zero_len = {DATA_TRIPS: [seg(now, now)]}
    assert mark_day(zero_len, date(2026, 8, 31), now) is True
    assert hours_by_day(zero_len, now)[date(2026, 8, 31)] > 0
    # Self-heal check: the clamped duplicate merges on the next load.
    assert normalize_trips(zero_len, now) is False


def test_mark_day_not_blocked_by_midnight_blink_segment():
    """A segment ending 10s after midnight is 0.00h but markable.

    The 00:00:10 back press leaves a 10-second segment: hours rounds
    it to 0.0 (grey cell), and mark_day must accept the backfill
    instead of silently refusing it behind the date interval.
    """
    now = dt(2026, 8, 31, 10)
    blink = {
        DATA_TRIPS: [
            {
                TRIP_START: "2026-08-30T00:00:00+08:00",
                TRIP_END: "2026-08-30T00:00:10+08:00",
            }
        ]
    }
    assert hours_by_day(blink, now).get(date(2026, 8, 30), 0) == 0
    assert mark_day(blink, date(2026, 8, 30), now) is True
    assert hours_by_day(blink, now)[date(2026, 8, 30)] > 0
    # The blink segment and the backfilled full day merge on reload.
    assert normalize_trips(blink, now) is True
    assert len(blink[DATA_TRIPS]) == 1
