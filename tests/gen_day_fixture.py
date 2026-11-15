"""Generate tests/fixtures/marked-days.json from logic.iter_marked_dates.

The fixture pins the segment -> marked-day mapping that panel.js and
www/trip-count-card.js must reproduce with their local _dayCovered
implementations (trip-viz-124 R1 #6): three implementations of "which
calendar days a segment covers" used to drift silently against
iter_marked_dates, the single source the sensors are derived from. The
node parity test (tests/dom/day-parity.test.mjs) asserts both JS sides
against this file; CI regenerates it and fails on drift, so an
iter_marked_dates change without a regenerated fixture turns red.

shortcut: all timestamps are fixed mid-day values in a fixed +08:00
offset chosen so UTC and +08:00 runners derive the same local dates; a
runner further west (e.g. UTC-6) sees the open segment end one day
earlier. Upgrade to explicit per-runner expectations if a non-UTC/+08:00
CI leg ever exists.

Regenerate: python tests/gen_day_fixture.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "custom_components" / "trip_count"))

from logic import iter_marked_dates  # noqa: E402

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
]


def main() -> int:
    marked = sorted(day.isoformat() for day in iter_marked_dates(TRIPS, NOW))
    fixture = {"marked_days": marked, "now": NOW.isoformat(), "trips": TRIPS}
    out = REPO_ROOT / "tests" / "fixtures" / "marked-days.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(fixture, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"wrote {out} ({len(marked)} marked days)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
