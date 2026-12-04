"""Generate tests/fixtures/marked-days.json from the logic.py derivation.

The fixture pins EVERYTHING the node parity test
(tests/dom/day-parity.test.mjs) asserts the dev mock against — the
eleven payload diffs: the two-layer business stats (years, months,
trips_per_year, trip_count, longest), the away-hours maps
(hours/years_hours) that are the heatmap's only data source, the
open-trip surface (open_trip, day_n) and the pass-through echo
(now, trips). CI regenerates it and fails on drift, so any logic.py
derivation change without a regenerated fixture turns red — the mock
(harness fidelity) can never silently drift from the authoritative
server pipeline in web.py. The former three-way _dayCovered parity is
gone with the two-layer model: the panel and the card render
payload.hours directly (one derivation point on the server), and their
correctness lives in the DOM regressions instead.

shortcut: all timestamps are fixed mid-day values in a fixed +08:00
offset. Since F-583 every day attribution consumes now's zone (not the
stored offsets) and the mock pins +08:00 by construction, so the output
is runner-timezone independent — CI additionally sets TZ=Asia/Shanghai
for the zone-sensitive DOM stripe nail (F-618/F-620).

Regenerate: python tests/gen_day_fixture.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "custom_components" / "trip_count"))

from logic import (  # noqa: E402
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

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 9, 1, 10, 0, tzinfo=TZ)

# Fixed segments (post-normalize canonical shape): closed multi-day,
# same-day round trip, cross-year, and an open segment that extends
# through the fixed now.
TRIPS = [
    {"start": "2026-08-20T08:00:00+08:00", "end": "2026-08-24T20:00:00+08:00"},
    {"start": "2026-08-26T08:00:00+08:00", "end": "2026-08-26T20:00:00+08:00"},
    {"start": "2025-12-30T09:00:00+08:00", "end": "2026-01-03T18:00:00+08:00"},
    {"start": "2026-08-28T09:00:00+08:00", "end": None},
    # 2024: only same-day outings — the away-hours year that must stay
    # reachable in the panel year nav WITHOUT appearing in the business
    # years/months/trips (F-584), plus the heat-tier and rounding
    # discriminator days (F-588/F-592): 2h -> lvl1, 6h -> lvl2,
    # 20min -> 0.33h.
    {"start": "2024-03-05T10:00:00+08:00", "end": "2024-03-05T12:00:00+08:00"},
    {"start": "2024-06-10T09:00:00+08:00", "end": "2024-06-10T15:00:00+08:00"},
    {"start": "2024-09-15T08:00:00+08:00", "end": "2024-09-15T08:20:00+08:00"},
    # 2023: knockout-threshold boundary pair (TRIP-BLUCIAN-131 R1 [2]/TB).
    # 3.6h fully covers the 0-3.5h band (cut), 3.4h leaves the last 0.1h
    # uncovered (no cut) at KNOCKOUT_MIN_COVER=1.0. Neither crosses the
    # 04:00 judge point, so the business stats stay untouched — hours
    # gains the two days, years_hours gains 2023: 7.0.
    {"start": "2023-05-10T00:00:00+08:00", "end": "2023-05-10T03:36:00+08:00"},
    {"start": "2023-05-11T00:00:00+08:00", "end": "2023-05-11T03:24:00+08:00"},
    # 2023-06-15: judged-start discriminator (F-651, R2 [6]). The start
    # sits EXACTLY on the 04:00 decision point: logic.py:306 judges
    # `point >= start` (e6e1a56 half-open verdict) and counts the day.
    # Displacement: 2023 gains 1 business day / 1 trip (years/months/
    # trips_per_year/trip_count +1), hours gains 2023-06-15 = 2.25
    # (04:00->06:15), years_hours 7.0 -> 9.25; longest stays 4 days
    # (1 < 4); no DOM assert touches 2023 counts. The mock only judges
    # this day after its `cp >= startMs` fix -> day-parity red on the
    # old exclusive form (M16 reverts that line -> red again).
    {"start": "2023-06-15T04:00:00+08:00", "end": "2023-06-15T06:15:00+08:00"},
]


JUDGE_HOUR = 4  # the web.py default decision point


def main() -> int:
    # The derivation functions read data.get(DATA_TRIPS).
    data = {DATA_TRIPS: TRIPS}
    hours = hours_by_day(data, NOW)
    years = days_by_year(data, NOW, JUDGE_HOUR)
    per_year = trips_per_year(data, NOW, JUDGE_HOUR)
    longest = longest_trip(data, NOW, JUDGE_HOUR)
    year_hours = hours_by_year(data, NOW)
    fixture = {
        "now": NOW.isoformat(),
        "trips": TRIPS,
        "judge_hour": JUDGE_HOUR,
        "hours": {day.isoformat(): hours[day] for day in sorted(hours)},
        "years": {str(year): years[year] for year in sorted(years)},
        "months": {
            str(year): {
                str(month): days_by_month(data, NOW, JUDGE_HOUR, year)[month]
                for month in sorted(days_by_month(data, NOW, JUDGE_HOUR, year))
            }
            for year in sorted(years)
        },
        "trips_per_year": {str(year): per_year[year] for year in sorted(per_year)},
        "trip_count": trip_count(data, NOW, JUDGE_HOUR),
        "longest": None
        if longest is None
        else {
            "start": longest[TRIP_START],
            "end": longest[TRIP_END],
            "days": trip_judged_day_count(longest, NOW, JUDGE_HOUR),
        },
        "open_trip": open_trip(data),
        "day_n": current_trip_day_n(data, NOW),
        "years_hours": {str(year): year_hours[year] for year in sorted(year_hours)},
    }
    out = REPO_ROOT / "tests" / "fixtures" / "marked-days.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(fixture, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(
        f"wrote {out} ({len(hours)} hour days, "
        f"{fixture['trip_count']} business trips)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
