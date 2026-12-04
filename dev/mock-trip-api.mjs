/**
 * Shared offline mock of the trip_count REST API (dev harnesses + CI).
 *
 * Used by dev/index.html, dev/card.html and the node DOM regressions
 * (tests/dom/), so the mock the CI panel sees is the same one that
 * renders in a real browser. Payload assembly mirrors web.py at harness
 * fidelity; the authoritative derivation stays in logic.py / web.py and
 * their pytest nails.
 *
 * Mutation-endpoint fence (R2 [6], shortcut): mark_day/undo_day
 * implement ISOLATED-day semantics only (push/splice) — no day-adjacent
 * merge and no split/truncate (see logic.py:528-548/574-607). DOM tests
 * must assert mutated state only on days with no day-adjacent segments
 * (currently 2026-08-05, 2024-01-10, 2024-09-15); adjacency semantics
 * live in pytest, and split-rendering truth is pinned by the
 * direct-payload block in panel-dom.test.mjs.
 */

export function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const DAY_MS = 24 * 3600 * 1000;
const TZ_MS = 8 * 3600 * 1000; // fixture zone +08:00 (fixed offset, no DST)
const JUDGE_HOUR = 4; // business-trip decision point (web.py default)

const pad = (n) => String(n).padStart(2, "0");

// Parse an ISO timestamp into epoch ms. A MISSING timezone suffix is
// interpreted in the fixture zone (+08:00), never the runner's — the
// 04:00 decision point crosses days in UTC, so local getters would make
// the derivation runner-dependent.
function parseInstant(s) {
  const m = s.match(
    /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?(\.\d+)?(Z|[+-]\d{2}:\d{2})?$/,
  );
  if (!m) return NaN;
  const [, y, mo, d, h, mi, sec, frac, tz] = m;
  let ms = Date.UTC(+y, +mo - 1, +d, +h, +mi, +(sec || 0));
  if (frac) ms += Math.round(Number("0" + frac) * 1000);
  if (tz && tz !== "Z") {
    const sign = tz[0] === "-" ? -1 : 1;
    ms -= sign * (+tz.slice(1, 3) * 3600 + +tz.slice(-2) * 60) * 1000;
  } else if (!tz) {
    ms -= TZ_MS;
  }
  return ms;
}

// Epoch ms of the fixture-zone midnight of the wall day of an instant.
function wallMidnight(ms) {
  const wall = new Date(ms + TZ_MS);
  return (
    Date.UTC(wall.getUTCFullYear(), wall.getUTCMonth(), wall.getUTCDate()) -
    TZ_MS
  );
}

function isoOfDay(ms) {
  const wall = new Date(ms + TZ_MS);
  return `${wall.getUTCFullYear()}-${pad(wall.getUTCMonth() + 1)}-${pad(
    wall.getUTCDate(),
  )}`;
}

// Decision points inside [startMs, endMs) as wall midnights — the START
// boundary is inclusive (logic.py:306 judges point >= start, F-651).
function judgedDays(startMs, endMs) {
  const days = [];
  for (let day = wallMidnight(startMs); day <= wallMidnight(endMs); day += DAY_MS) {
    const cp = day + JUDGE_HOUR * 3600000;
    if (cp >= startMs && cp < endMs) days.push(day);
  }
  return days;
}

export function createMockHass({ trips, now, base } = {}) {
  const state = (trips || []).map((t) => ({ ...t }));
  // Verbatim pass-through (fixture format included) so the DOM tests can
  // diff payload.now against the fixture byte for byte. A dev page may
  // hand us a Date object (F-589): normalize before parseInstant sees it.
  const nowISO =
    now instanceof Date ? now.toISOString() : (now ?? new Date().toISOString());
  const origin =
    base ?? (typeof location === "undefined" ? "http://ha.local/" : location.href);

  function payload() {
    const nowMs = parseInstant(nowISO);
    const years = {};
    const months = {};
    const perYear = {};
    const dayHours = {};
    for (const t of state) {
      const startMs = parseInstant(t.start);
      const endMs = t.end ? parseInstant(t.end) : nowMs;
      if (Number.isNaN(startMs) || Number.isNaN(endMs)) continue;
      // Away hours per wall day over ALL segments: overlap of the
      // segment with each fixture-zone day [00:00, 24:00).
      for (
        let day = wallMidnight(startMs);
        day <= wallMidnight(endMs);
        day += DAY_MS
      ) {
        const lo = Math.max(startMs, day);
        const hi = Math.min(endMs, day + DAY_MS);
        if (hi > lo) {
          const iso = isoOfDay(day);
          dayHours[iso] = (dayHours[iso] || 0) + (hi - lo) / 3600000;
        }
      }
      // Business layer: only segments crossing a decision point count,
      // attributed to the start year (logic.trips_per_year).
      const judged = judgedDays(startMs, endMs);
      if (judged.length > 0) {
        const startY = new Date(startMs + TZ_MS).getUTCFullYear();
        perYear[startY] = (perYear[startY] || 0) + 1;
        for (const day of judged) {
          const wall = new Date(day + TZ_MS);
          const yy = wall.getUTCFullYear();
          const mm = wall.getUTCMonth() + 1;
          years[yy] = (years[yy] || 0) + 1;
          months[yy] = months[yy] || {};
          months[yy][mm] = (months[yy][mm] || 0) + 1;
        }
      }
    }
    // Longest = most business days, ties keep the first (strict >,
    // matching logic.longest_trip); start/end pass through verbatim.
    let longest = null;
    for (const t of state) {
      const startMs = parseInstant(t.start);
      const endMs = t.end ? parseInstant(t.end) : nowMs;
      if (Number.isNaN(startMs) || Number.isNaN(endMs)) continue;
      const days = judgedDays(startMs, endMs).length;
      if (days > 0 && (!longest || days > longest.days)) {
        longest = { start: t.start, end: t.end ?? null, days };
      }
    }
    const open = state.find((t) => t.end === null) || null;
    const dayN = open
      ?
        Math.round(
          (wallMidnight(nowMs) - wallMidnight(parseInstant(open.start))) /
            DAY_MS,
        ) + 1
      : null;
    const round2 = (h) => Math.round(h * 100) / 100;
    // years_hours sums the ALREADY-ROUNDED per-day values, matching
    // logic.hours_by_year (round per day, then add — F-592; summing the
    // raw hours diverged by a cent on 20-minute segments).
    const yearHours = {};
    for (const [iso, h] of Object.entries(dayHours)) {
      const yy = +iso.slice(0, 4);
      yearHours[yy] = (yearHours[yy] || 0) + round2(h);
    }
    return {
      ok: true,
      now: nowISO,
      trips: state.map((t) => ({ ...t })),
      cleanable: false,
      cleanable_until: null,
      years,
      months,
      trips_per_year: perYear,
      trip_count: Object.values(perYear).reduce((a, b) => a + b, 0),
      longest,
      open_trip: open,
      day_n: dayN,
      hours: Object.fromEntries(
        Object.entries(dayHours).map(([iso, h]) => [iso, round2(h)]),
      ),
      years_hours: Object.fromEntries(
        Object.entries(yearHours).map(([yy, h]) => [yy, round2(h)]),
      ),
    };
  }

  async function fetchWithAuth(url, opts = {}) {
    const path = new URL(url, origin).pathname;
    if (path === "/api/trip_count/data") return jsonResponse(payload());
    if (path === "/api/trip_count/mark_day" && opts.method === "POST") {
      const body = JSON.parse(opts.body);
      state.push({ start: `${body.date}T00:00:00`, end: `${body.date}T23:59:59` });
      state.sort((a, b) => String(a.start).localeCompare(String(b.start)));
      return jsonResponse(payload());
    }
    if (path === "/api/trip_count/undo_day" && opts.method === "POST") {
      const body = JSON.parse(opts.body);
      const target = wallMidnight(parseInstant(`${body.date}T00:00:00`));
      const hit = state.find((t) => {
        const s = wallMidnight(parseInstant(t.start));
        const e = wallMidnight(
          t.end ? parseInstant(t.end) : parseInstant(nowISO),
        );
        return target >= s && target <= e;
      });
      if (hit && hit.end === null) {
        return jsonResponse({ ok: false, error_key: "undo_day_in_open_trip" }, 400);
      }
      if (hit) {
        state.splice(state.indexOf(hit), 1);
        return jsonResponse(payload());
      }
      return jsonResponse({ ok: false, error: "undo_day matched no marked day" }, 400);
    }
    return jsonResponse({ ok: false, error: `mock 未实现: ${path}` }, 404);
  }

  return { language: "zh-Hans", fetchWithAuth, payload };
}
