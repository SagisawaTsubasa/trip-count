/**
 * DOM regression for the trip_count panel (trip-viz-124 R1 #7).
 *
 * Runs the production static/panel.js in jsdom against the shared mock
 * REST API (dev/mock-trip-api.mjs) with the committed fixture segments
 * (tests/fixtures/marked-days.json). Covers: initial load (stats, open
 * badge, marked cells), the mark -> undo cell round trip, the error_key
 * -> zh toast mapping, the refresh-success toast clear (R1 #4), the
 * _mutate sequence invalidation nail (R1 #2) and the dev server static
 * mapping (/trip_count/panel.js, /trip_count/www/trip-count-card.js ->
 * HTTP 200).
 */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, "..", "..");
const fixture = JSON.parse(
  readFileSync(path.join(repo, "tests", "fixtures", "marked-days.json"), "utf8"),
);

const { JSDOM } = await import("jsdom");
const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "http://ha.local/",
});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.customElements = dom.window.customElements;

const { createMockHass, jsonResponse } = await import(
  pathToFileURL(path.join(repo, "dev", "mock-trip-api.mjs")).href
);
await import(
  pathToFileURL(
    path.join(repo, "custom_components", "trip_count", "static", "panel.js"),
  ).href
);

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

async function until(fn, label, timeoutMs = 3000) {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    try {
      const value = fn();
      if (value) return value;
    } catch (err) {
      // A re-render replaces shadow children mid-poll; keep waiting.
    }
    if (Date.now() > deadline) assert.fail(`timeout waiting for ${label}`);
    await tick();
  }
}

const NOW = "2026-09-01T10:00:00+08:00";
const fixtureTrips = () => JSON.parse(JSON.stringify(fixture.trips));

function mountPanel(mockHass) {
  const el = document.createElement("trip-count-page");
  document.body.appendChild(el);
  el.hass = mockHass;
  return el;
}

function statNum(el, index) {
  return el.shadowRoot.querySelectorAll(".stat .num")[index].textContent;
}

// -- initial load -------------------------------------------------------
{
  const el = mountPanel(createMockHass({ trips: fixtureTrips(), now: NOW }));
  const stats = await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "initial stats",
  );
  const badge = await until(
    () => el.shadowRoot.querySelector(".head .badge"),
    "open badge",
  );
  assert.equal(badge.textContent, "离家 · 第 5 天");
  const nums = stats.querySelectorAll(".stat .num");
  // Two-layer stats (fixture authority): [away hours, business days,
  // business trips, longest, selected-month business days].
  assert.ok(nums[0].textContent.startsWith("283"), `year hours: ${nums[0].textContent}`);
  assert.ok(nums[1].textContent.startsWith("11"), `year days: ${nums[1].textContent}`);
  assert.ok(nums[2].textContent.startsWith("2"), `year trips: ${nums[2].textContent}`);
  assert.ok(nums[3].textContent.startsWith("4"), `longest: ${nums[3].textContent}`);
  // The selected month follows the runner-local month of payload.now
  // (panel initializes _viewMonth from it), so derive the expectation
  // from the same source instead of hard-coding a zone (F-618).
  const localMonth = new Date(NOW).getMonth() + 1;
  assert.ok(
    nums[4].textContent.startsWith(
      String(fixture.months["2026"][localMonth] ?? 0),
    ),
    `month days: ${nums[4].textContent}`,
  );
  const dayCell = (m, d) => el.shadowRoot.querySelectorAll(".monthcol")[m].children[d];
  assert.ok(dayCell(7, 20).classList.contains("on"), "8-20 marked");
  assert.ok(!dayCell(7, 25).classList.contains("on"), "8-25 unmarked");
  assert.ok(dayCell(7, 25).classList.contains("past"), "8-25 clickable");
  assert.ok(dayCell(7, 26).classList.contains("on"), "8-26 marked");
  el.remove();
}

// -- mark -> undo round trip --------------------------------------------
{
  const el = mountPanel(createMockHass({ trips: fixtureTrips(), now: NOW }));
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "roundtrip stats");
  const dayCell = () => el.shadowRoot.querySelectorAll(".monthcol")[7].children[25];
  const day25 = await until(() => {
    const cell = dayCell();
    return cell && cell.classList.contains("past") ? cell : null;
  }, "day 25 cell");
  day25.click();
  await until(() => {
    const cell = dayCell();
    return cell && cell.classList.contains("on") ? cell : null;
  }, "day 25 marked");
  assert.ok(statNum(el, 0).startsWith("307"), `after mark: ${statNum(el, 0)}`);
  dayCell().click();
  await until(() => {
    const cell = dayCell();
    return cell && !cell.classList.contains("on") ? cell : null;
  }, "day 25 unmarked again");
  assert.ok(statNum(el, 0).startsWith("283"), `after undo: ${statNum(el, 0)}`);
  el.remove();
}

// -- error_key -> zh toast mapping + refresh clears the banner ----------
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "toast stats");
  el.hass = {
    language: "zh-Hans",
    async fetchWithAuth(url, opts = {}) {
      if (!opts.method) return mock.fetchWithAuth(url, opts);
      return new Response(
        JSON.stringify({ ok: false, error_key: "undo_day_in_open_trip" }),
        { status: 400, headers: { "Content-Type": "application/json" } },
      );
    },
  };
  const dayCell = () => el.shadowRoot.querySelectorAll(".monthcol")[7].children[21];
  const day21 = await until(() => {
    const cell = dayCell();
    return cell && cell.classList.contains("on") ? cell : null;
  }, "day 21 covered cell");
  day21.click();
  const toast = await until(() => el.shadowRoot.querySelector(".toast"), "error toast");
  assert.equal(toast.textContent, "该日期在正在进行的出差段内，请先按「回家」闭段再撤销。");
  el.hass = mock;
  await el._refresh();
  assert.equal(el.shadowRoot.querySelector(".toast"), null, "refresh clears the banner");
  el.remove();
}

// -- _mutate invalidates an in-flight poll (R1 #2) -----------------------
{
  let releaseGet;
  const parkedGet = new Promise((resolve) => {
    releaseGet = resolve;
  });
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  // Freeze the payload BEFORE the mutation (R2 #2): the parked GET must
  // answer with the pre-mutation snapshot. Recomputing mock.payload()
  // after releaseGet made the old pin vacuous — it answered with the
  // post-mutation value, so deleting the seq guard still passed.
  const frozen = mock.payload();
  const seqMock = {
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (!opts.method) return parkedGet.then(() => jsonResponse(frozen));
      return mock.fetchWithAuth(url, opts);
    },
  };
  const el = mountPanel(seqMock);
  await tick(); // let the parked GET issue (seq = 1)
  // Payload has not loaded yet, so the click path cannot be used here;
  // the mutation entry itself is what R1 #2 pins (click path above).
  el._mutate("/api/trip_count/mark_day", new Date(2026, 7, 25));
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "seq stats");
  assert.ok(statNum(el, 0).startsWith("307"), `mutation applied: ${statNum(el, 0)}`);
  releaseGet(); // the stale pre-mutation GET lands now
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.ok(
    statNum(el, 0).startsWith("307"),
    `stale poll must not overwrite the mutation payload: ${statNum(el, 0)}`,
  );
  el.remove();
}

// -- _mutate out-of-order responses: the later click wins (R2 #4) --------
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "ooo stats",
  );
  // Park every POST: the two rapid clicks must not be able to see each
  // other's response before both settle.
  const pending = new Map();
  el.hass = {
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (!opts.method) return mock.fetchWithAuth(url, opts);
      return new Promise((resolve) => {
        pending.set(JSON.parse(opts.body).date, resolve);
      });
    },
  };
  // A = mark 8-25 (unmarked in the fixture), B = undo 8-24 (covered by
  // the 8-20..8-24 segment). Both POSTs park, then settle in REVERSE
  // order: B (later click) first with a fresh payload, A (earlier click)
  // last with a stale one — the stale response must be discarded.
  const base = mock.payload();
  const stale = { ...base, years: { ...base.years, 2026: 91 } };
  const fresh = { ...base, years: { ...base.years, 2026: 93 } };
  const dayCell = (d) =>
    el.shadowRoot.querySelectorAll(".monthcol")[7].children[d];
  (
    await until(() => {
      const cell = dayCell(25);
      return cell && cell.classList.contains("past") ? cell : null;
    }, "ooo day 25")
  ).click();
  (
    await until(() => {
      const cell = dayCell(24);
      return cell && cell.classList.contains("past") ? cell : null;
    }, "ooo day 24")
  ).click();
  await tick();
  assert.ok(
    pending.has("2026-08-25") && pending.has("2026-08-24"),
    "both POSTs parked",
  );
  pending.get("2026-08-24")(jsonResponse(fresh)); // later click settles first
  await until(() => statNum(el, 1).startsWith("93"), "fresh payload renders");
  pending.get("2026-08-25")(jsonResponse(stale)); // earlier click settles last
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.ok(
    statNum(el, 1).startsWith("93"),
    `stale mutation response must be discarded: ${statNum(el, 1)}`,
  );
  el.remove();
}

// -- a poll issued mid-POST cannot swallow the mutation (R3 #4) ----------
{
  let releaseGet;
  const parkedGet = new Promise((resolve) => {
    releaseGet = resolve;
  });
  let releasePost;
  const parkedPost = new Promise((resolve) => {
    releasePost = resolve;
  });
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "swallow stats",
  );
  const frozen = mock.payload(); // the parked GET answers pre-mutation
  el.hass = {
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (!opts.method) return parkedGet.then(() => jsonResponse(frozen));
      return parkedPost.then(() => mock.fetchWithAuth(url, opts));
    },
  };
  // Click mark 8-25 (the POST parks), then the 30s poll fires mid-POST
  // and parks too — the poll now carries the LARGER number.
  const dayCell = () => el.shadowRoot.querySelectorAll(".monthcol")[7].children[25];
  (
    await until(() => {
      const cell = dayCell();
      return cell && cell.classList.contains("past") ? cell : null;
    }, "swallow day 25")
  ).click();
  await tick();
  el._refresh();
  await tick();
  // The poll lands FIRST with the stale pre-mutation snapshot; under the
  // old shared counter the POST response was then discarded (mutation
  // lost, error toast path equally swallowed). The mutation must win.
  releaseGet();
  await new Promise((resolve) => setTimeout(resolve, 50));
  releasePost();
  await until(() => statNum(el, 0).startsWith("307"), "mutation still lands");
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.ok(
    statNum(el, 0).startsWith("307"),
    `late poll must not discard the settled mutation: ${statNum(el, 0)}`,
  );
  el.remove();
}

// -- F-569: the month stat follows the SELECTED month of any year --------
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "f569 stats",
  );
  el._shiftYear(-1); // 2025: the old current-year gate rendered 0 here.
  el._selectMonth(11); // December 2025 — 1 business day in the fixture.
  await tick();
  const nums = el.shadowRoot.querySelectorAll(".stat .num");
  assert.ok(
    nums[0].textContent.startsWith("39"),
    `2025 away hours: ${nums[0].textContent}`,
  );
  assert.ok(
    nums[4].textContent.startsWith("1"),
    `selected-month business days: ${nums[4].textContent}`,
  );
  el.remove();
}

// -- F-570: a failed mutation's toast survives stale in-flight polls -----
{
  let releaseGet;
  const parkedGet = new Promise((resolve) => {
    releaseGet = resolve;
  });
  let releasePost;
  const parkedPost = new Promise((resolve) => {
    releasePost = resolve;
  });
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "f570 stats",
  );
  const frozen = mock.payload(); // the parked GET answers pre-mutation
  let postSettled = false;
  el.hass = {
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (!opts.method) return parkedGet.then(() => jsonResponse(frozen));
      // Park the POST so the poll can genuinely be IN FLIGHT when the
      // mutation fails (the old nail never issued a GET -> vacuous).
      return parkedPost.then(() => {
        postSettled = true;
        return new Response(
          JSON.stringify({ ok: false, error_key: "undo_day_in_open_trip" }),
          { status: 400, headers: { "Content-Type": "application/json" } },
        );
      });
    },
  };
  const dayCell = () =>
    el.shadowRoot.querySelectorAll(".monthcol")[7].children[21];
  (
    await until(() => {
      const cell = dayCell();
      return cell && cell.classList.contains("on") ? cell : null;
    }, "f570 covered cell")
  ).click();
  await tick(); // the POST is parked mid-flight now
  el._refresh(); // an in-flight poll with the LATER poll number
  await tick();
  releasePost(); // the POST settles with the error
  await until(() => el.shadowRoot.querySelector(".toast"), "f570 error toast");
  releaseGet(); // the stale pre-mutation poll lands AFTER the failure
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.ok(postSettled, "the POST must have settled with the error");
  assert.ok(
    el.shadowRoot.querySelector(".toast"),
    "error toast must survive a stale poll (F-570)",
  );
  el.remove();
}
// -- F-584/F-588: hours-only year reachable + all four heat tiers --------
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "f584 stats",
  );
  // 2024 has only same-day outings: absent from the business years, but
  // the years_hours union must keep it in the nav (F-584).
  el._viewYear = 2024;
  el._viewMonth = 2; // March
  el._render();
  await tick();
  const nums = el.shadowRoot.querySelectorAll(".stat .num");
  assert.ok(
    nums[0].textContent.startsWith("8.33"),
    `2024 away hours: ${nums[0].textContent}`,
  );
  assert.ok(
    nums[1].textContent.startsWith("0"),
    `2024 business days: ${nums[1].textContent}`,
  );
  const dayCell = (m, d) =>
    el.shadowRoot.querySelectorAll(".monthcol")[m].children[d];
  const mar5 = dayCell(2, 5); // 2024-03-05, 2h
  assert.ok(mar5.classList.contains("on"), "2024-03-05 shaded");
  assert.ok(mar5.classList.contains("lvl1"), "2h is lvl1");
  const jun10 = dayCell(5, 10); // 2024-06-10, 6h
  assert.ok(jun10.classList.contains("on"), "2024-06-10 shaded");
  assert.ok(jun10.classList.contains("lvl2"), "6h is lvl2");
  // The remaining two tiers hit on 2026 data: 10h -> lvl3, 12h -> lvl4.
  el._viewYear = 2026;
  el._viewMonth = 8; // September
  el._render();
  await tick();
  const sep1 = el.shadowRoot.querySelectorAll(".monthcol")[8].children[1];
  assert.ok(sep1.classList.contains("lvl3"), "10h is lvl3");
  const aug26 = el.shadowRoot.querySelectorAll(".monthcol")[7].children[26];
  assert.ok(aug26.classList.contains("lvl4"), "12h is lvl4");
  // The five stat labels carry the two-layer split (label order nail).
  const labels = [...el.shadowRoot.querySelectorAll(".stat .lbl")].map(
    (n) => n.textContent,
  );
  assert.deepEqual(labels, [
    "2026 年离家小时",
    "2026 年出差天数",
    "2026 年出差次数",
    "最长单次",
    "9 月出差天数",
  ]);
  el.remove();
}

// -- month-view 24h stripes (F-620) --------------------------------------
// TZ premise: the runner runs with TZ=Asia/Shanghai (CI env; the dev
// machine is +08:00). _hourCovered renders in the browser's local zone
// by design (documented shortcut in panel.js).
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "stripe stats",
  );
  el._viewYear = 2026;
  el._viewMonth = 8; // September
  el._render();
  await tick();
  const rows = el.shadowRoot.querySelectorAll(".monthview .dayrow");
  const sep1on = rows[0].querySelectorAll(".hourcell.on").length;
  // 9/1 is covered 00:00-10:00 by the open segment -> 10 lit cells.
  assert.equal(sep1on, 10, `9/1 stripe lit hours: ${sep1on}`);
  const onDay = rows[0].querySelector(".on-day");
  assert.ok(
    onDay && onDay.textContent.includes("10"),
    `9/1 on-day label: ${onDay && onDay.textContent}`,
  );
  const sep2on = rows[1].querySelectorAll(".hourcell.on").length;
  assert.equal(sep2on, 0, `9/2 stripe must be dark: ${sep2on}`);
  assert.equal(rows[1].querySelector(".on-day"), null, "9/2 has no on-day label");
  el.remove();
}

// -- dev server static mapping (panel + card assets, R1 #7) --------------
async function startServe() {
  let lastErr;
  for (const bin of ["python", "python3"]) {
    try {
      const child = spawn(bin, [path.join(repo, "dev", "serve.py"), "0"], {
        stdio: ["ignore", "pipe", "pipe"],
      });
      const port = await new Promise((resolve, reject) => {
        let out = "";
        const timer = setTimeout(() => reject(new Error("serve timeout")), 10000);
        child.stdout.on("data", (chunk) => {
          out += chunk;
          const match = out.match(/http:\/\/127\.0\.0\.1:(\d+)\//);
          if (match) {
            clearTimeout(timer);
            resolve(Number(match[1]));
          }
        });
        child.on("error", (err) => {
          clearTimeout(timer);
          reject(err);
        });
      });
      return { child, port };
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr;
}

{
  const { child, port } = await startServe();
  try {
    const base = `http://127.0.0.1:${port}`;
    const panelResp = await fetch(`${base}/trip_count/panel.js`);
    assert.equal(panelResp.status, 200, "panel.js over /trip_count/");
    assert.ok((await panelResp.text()).includes("trip-count-page"));
    const cardResp = await fetch(`${base}/trip_count/www/trip-count-card.js`);
    assert.equal(cardResp.status, 200, "card over /trip_count/www/");
    assert.ok((await cardResp.text()).includes("trip-count-card"));
  } finally {
    child.kill();
  }
}

console.log("panel DOM regressions OK");
