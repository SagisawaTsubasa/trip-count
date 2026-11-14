"""Unit tests for the pure counting logic of the trip_count integration."""

from datetime import datetime, timedelta, timezone

from logic import (
    DATA_DAYS,
    DATA_LAST_COUNTED,
    DATA_TRIP_START,
    add_elapsed_hours,
    count_days_by_year,
    current_trip_hours,
    next_boundary,
    prune_daily_hours,
    reconcile_days,
    snapshot_hours,
    today_hours,
    total_hours,
)

TZ = timezone(timedelta(hours=8))


def dt(year, month, day, hour=0, minute=0):
    """Build an aware datetime in the test timezone."""
    return datetime(year, month, day, hour, minute, tzinfo=TZ)


def test_next_boundary_after_midnight():
    start = dt(2026, 8, 31, 10)
    assert next_boundary(start, 0) == dt(2026, 9, 1, 0)


def test_next_boundary_custom_hour():
    start = dt(2026, 8, 31, 10)
    assert next_boundary(start, 4) == dt(2026, 9, 1, 4)


def test_next_boundary_same_hour_is_next_day():
    start = dt(2026, 8, 31, 8)
    assert next_boundary(start, 8) == dt(2026, 9, 1, 8)


def test_same_day_short_trip_counts_no_days():
    counts = count_days_by_year(dt(2026, 8, 31, 10), dt(2026, 8, 31, 20), 0)
    assert counts == {}


def test_overnight_trip_counts_one_day():
    counts = count_days_by_year(dt(2026, 8, 31, 23), dt(2026, 9, 1, 1), 0)
    assert counts == {2026: 1}


def test_multi_day_trip_counts_two_days():
    counts = count_days_by_year(dt(2026, 8, 31, 10), dt(2026, 9, 2, 20), 0)
    assert counts == {2026: 2}


def test_custom_boundary_hour():
    counts = count_days_by_year(dt(2026, 8, 31, 3), dt(2026, 9, 1, 10), 4)
    assert counts == {2026: 2}
    counts = count_days_by_year(dt(2026, 8, 31, 10), dt(2026, 9, 1, 20), 4)
    assert counts == {2026: 1}


def test_cross_year_attribution():
    counts = count_days_by_year(dt(2026, 12, 30, 10), dt(2027, 1, 1, 10), 0)
    assert counts == {2026: 1, 2027: 1}


def test_reconcile_fresh_trip():
    data = {
        DATA_DAYS: {},
        DATA_TRIP_START: dt(2026, 8, 31, 22).isoformat(),
        DATA_LAST_COUNTED: None,
    }
    assert reconcile_days(data, dt(2026, 9, 1, 8), 0) == 1
    assert data[DATA_DAYS]["2026"] == 1
    assert data[DATA_LAST_COUNTED] == "2026-09-01"


def test_reconcile_same_day_counts_nothing():
    data = {
        DATA_DAYS: {},
        DATA_TRIP_START: dt(2026, 8, 31, 10).isoformat(),
        DATA_LAST_COUNTED: None,
    }
    assert reconcile_days(data, dt(2026, 8, 31, 20), 0) == 0
    assert data[DATA_DAYS] == {}
    assert data[DATA_LAST_COUNTED] is None


def test_reconcile_restart_catches_up():
    data = {
        DATA_DAYS: {},
        DATA_TRIP_START: dt(2026, 8, 31, 10).isoformat(),
        DATA_LAST_COUNTED: "2026-09-01",
    }
    assert reconcile_days(data, dt(2026, 9, 3, 8), 0) == 2
    assert data[DATA_DAYS]["2026"] == 2
    assert data[DATA_LAST_COUNTED] == "2026-09-03"


def test_reconcile_does_not_double_count():
    data = {
        DATA_DAYS: {},
        DATA_TRIP_START: dt(2026, 8, 31, 10).isoformat(),
        DATA_LAST_COUNTED: "2026-09-01",
    }
    assert reconcile_days(data, dt(2026, 9, 2, 8), 0) == 1
    assert reconcile_days(data, dt(2026, 9, 2, 8), 0) == 0
    assert data[DATA_DAYS]["2026"] == 1


def test_snapshot_hours_no_double_count():
    data = {"away_since": dt(2026, 8, 31, 10).isoformat(), "daily_hours": {}}
    assert snapshot_hours(data, dt(2026, 8, 31, 11)) == 1.0
    assert snapshot_hours(data, dt(2026, 8, 31, 11, 30)) == 0.5
    assert data["daily_hours"]["2026-08-31"] == 1.5


def test_hours_split_across_midnight():
    daily = {}
    add_elapsed_hours(daily, dt(2026, 8, 31, 23), dt(2026, 9, 1, 1))
    assert daily["2026-08-31"] == 1.0
    assert daily["2026-09-01"] == 1.0


def test_total_hours_includes_live_partial():
    data = {"away_since": dt(2026, 8, 31, 10).isoformat(), "daily_hours": {}}
    assert total_hours(data, dt(2026, 8, 31, 13)) == 3.0
    assert today_hours(data, dt(2026, 8, 31, 13)) == 0.0


def test_prune_keeps_seven_days():
    now = dt(2026, 9, 7, 12)
    daily = {}
    for offset in range(10):
        day = (now.date() - timedelta(days=offset)).isoformat()
        daily[day] = 1.0
    assert prune_daily_hours(daily, now) is True
    assert len(daily) == 7
    assert daily[now.date().isoformat()] == 1.0


def test_current_trip_hours():
    data = {DATA_TRIP_START: dt(2026, 8, 31, 10).isoformat()}
    assert current_trip_hours(data, dt(2026, 8, 31, 13)) == 3.0
    assert current_trip_hours({}, dt(2026, 8, 31, 13)) == 0.0


def _main():
    """Run all tests without pytest."""
    tests = [name for name in globals() if name.startswith("test_")]
    for name in sorted(tests):
        globals()[name]()
        print(f"ok {name}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    _main()
