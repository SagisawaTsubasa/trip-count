/**
 * Shared offline mock of the trip_count REST API (dev harnesses + CI).
 *
 * Used by dev/index.html, dev/card.html and the node DOM regressions
 * (tests/dom/), so the mock the CI panel sees is the same one that
 * renders in a real browser. Payload assembly mirrors web.py at harness
 * fidelity; the authoritative derivation stays in logic.py / web.py and
 * their pytest nails.
 */

export function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const DAY = 24 * 3600 * 1000;

const dayOf = (iso) => {
  const d = new Date(iso);
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
};

export function createMockHass({ trips, now, base } = {}) {
  const state = (trips || []).map((t) => ({ ...t }));
  const nowDate = now ? new Date(now) : new Date();
  const origin =
    base ?? (typeof location === "undefined" ? "http://ha.local/" : location.href);

  function payload() {
    const years = {};
    const months = {};
    const perYear = {};
    for (const t of state) {
      const y = new Date(t.start).getFullYear();
      perYear[y] = (perYear[y] || 0) + 1;
      const end = t.end ? new Date(t.end) : nowDate;
      for (
        let d = dayOf(t.start);
        d <= dayOf(end.toISOString());
        d.setDate(d.getDate() + 1)
      ) {
        const yy = d.getFullYear();
        years[yy] = (years[yy] || 0) + 1;
        months[yy] = months[yy] || {};
        months[yy][d.getMonth() + 1] = (months[yy][d.getMonth() + 1] || 0) + 1;
      }
    }
    let longest = null;
    for (const t of state) {
      const end = t.end ? new Date(t.end) : nowDate;
      const days = Math.round((dayOf(end.toISOString()) - dayOf(t.start)) / DAY) + 1;
      if (!longest || days > longest.days) {
        longest = {
          start: new Date(t.start).toISOString(),
          end: t.end ? new Date(t.end).toISOString() : null,
          days,
        };
      }
    }
    const open = state.find((t) => t.end === null) || null;
    const dayN = open
      ? Math.round((dayOf(nowDate.toISOString()) - dayOf(open.start)) / DAY) + 1
      : null;
    return {
      ok: true,
      now: nowDate.toISOString(),
      trips: state.map((t) => ({ ...t })),
      cleanable: false,
      cleanable_until: null,
      years,
      months,
      trips_per_year: perYear,
      trip_count: state.length,
      longest,
      open_trip: open,
      day_n: dayN,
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
      const target = dayOf(`${body.date}T00:00:00`);
      const hit = state.find((t) => {
        const s = dayOf(t.start);
        const e = dayOf(t.end || nowDate.toISOString());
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
