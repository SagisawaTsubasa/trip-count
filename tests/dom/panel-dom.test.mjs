/**
 * DOM regression for the trip_count panel (trip-viz-124 R1 #7; rewritten
 * for the B lucian 期 1 structure, 文羽面板 B 批 TRIP-BLUCIAN-131).
 *
 * Runs the production static/panel.js in jsdom against the shared mock
 * REST API (dev/mock-trip-api.mjs) with the committed fixture segments
 * (tests/fixtures/marked-days.json). Covers: initial load (stats, open
 * badge, F2 month-block calendar with continuous heat depths and a
 * collapsed drill-down), the mark -> undo cell round trip (the bubbled
 * click opens the month drill-down), the error_key -> zh toast mapping,
 * the refresh-success toast clear (R1 #4), the _mutate sequence
 * invalidation nails (R1 #2 / R2 #4 / R3 #4 / F-570), the F-569 month
 * stat anchor under the new toggle semantics (with the December
 * knockout pair), the continuous color-mix depth mapping (replaces the
 * four-tier levels, F-588), the week-band month detail (single weekday
 * header, real-time-proportion fills, knockout dates, no side axis),
 * the dev server static mapping (/trip_count/panel.js,
 * /trip_count/www/trip-count-card.js -> HTTP 200), the knockout
 * threshold boundary nails (2023-05-10 3.6h cut vs 2023-05-11 3.4h
 * ink) and the exact-equality heat asserts (R1 #7).
 *
 * Boundary nails & mutation checklist (TRIP-BLUCIAN-131 R1-fix): the
 * 2023 pair pins BOTH knockout constants — M1 (MIN_COVER 1.0->0.6)
 * turns the 3.4h day red, M2/M3 (BAND_H 3.5->2.0/4.0) turn one of the
 * pair red; M4 a heatMix template typo turns the six exact heat
 * asserts red; M5 a wrong card year turns the F-644 equal red
 * (card-dom); M6 the confirm branch disabled turns the armed-undo
 * block red; M7 old stat labels turn the label deepEqual red; M8 the
 * bad-segment warn removed turns that block red; M9 the _viewMonth
 * reset removed turns the year-eviction block red. R2-fix: M10a/b/c
 * remove ONE paired armed clear each (mark success / mutation failure
 * / refresh failure) and turn the matching residual stage red; M11
 * the old hover title wording turns the title assert red; M12 removes
 * the year-switch _viewMonth reset and M13 the prev-button listener —
 * each turns the rewritten F-569 collapse red; M14 the conditional
 * rebind turns the live-node toggle-close red; M15a removes the
 * bad-end warn / M15b the whole end branch — each turns the end-warn
 * assert red while the start warn (M8) stays green; M16 reverts the
 * mock judgedDays start to exclusive and turns day-parity red.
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

// Day cell in the F2 mini month calendar: the block's children are the
// leading pads + day cells in CSS-grid row-major order, so day d sits
// at index firstDow + d - 1.
function yearCell(el, year, month, day) {
  const block = el.shadowRoot.querySelectorAll(".monthblock")[month];
  const firstDow = new Date(year, month, 1).getDay();
  return block.children[firstDow + day - 1];
}

// Day box in the week-band month detail: the 7 weekday headers come
// first, then leading pads + day boxes in row-major order.
function bandCell(el, year, month, day) {
  const grid = el.shadowRoot.querySelector(".monthview .mvgrid");
  const firstDow = new Date(year, month, 1).getDay();
  return grid.children[7 + firstDow + day - 1];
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
  assert.equal(nums[0].textContent, "283 h", "year hours");
  assert.equal(nums[1].textContent, "11 天", "year days");
  assert.equal(nums[2].textContent, "2 次", "year trips");
  assert.equal(nums[3].textContent, "4 天", "longest");
  // The month stat anchors to the runner-local month of payload.now
  // while the drill-down is collapsed, so derive the expectation from
  // the same source instead of hard-coding a zone (F-618).
  const localMonth = new Date(NOW).getMonth() + 1;
  assert.equal(
    nums[4].textContent,
    `${fixture.months["2026"][localMonth] ?? 0} 天`,
    "month days",
  );
  // F2 calendar shape: 12 mini month blocks with no captions, a single
  // shared weekday letter row, and a collapsed drill-down.
  const blocks = el.shadowRoot.querySelectorAll(".monthblock");
  assert.equal(blocks.length, 12, "4×3 month blocks");
  for (const block of blocks) {
    assert.equal(block.textContent, "", "无月标: mini blocks carry no text");
  }
  const dowRows = el.shadowRoot.querySelectorAll(".yeargrid .yc-dow");
  assert.equal(dowRows.length, 1, "weekday letters only on the top row");
  assert.deepEqual(
    [...dowRows[0].querySelectorAll(".dowslot:first-child span")].map(
      (s) => s.textContent,
    ),
    ["日", "一", "二", "三", "四", "五", "六"],
  );
  assert.equal(
    el.shadowRoot.querySelector(".monthview"),
    null,
    "drill-down starts collapsed",
  );
  // Heat cells: continuous color-mix depth (16h -> 70%, 12h -> 55%).
  // Exact equality (R1 #7): the cssstyle readback is byte-for-byte the
  // written string (probe-verified), so equality fails under a renamed
  // function/variable or a swapped gradient type where a substring
  // check would stay green.
  const aug20 = yearCell(el, 2026, 7, 20);
  assert.ok(aug20.classList.contains("on"), "8-20 marked");
  assert.equal(
    aug20.style.background,
    "color-mix(in srgb, var(--primary-color, #03a9f4) 70%, var(--card-background-color, #fff))",
    "16h -> 70% mix, exact string",
  );
  const aug26 = yearCell(el, 2026, 7, 26);
  assert.ok(aug26.classList.contains("on"), "8-26 marked");
  assert.equal(
    aug26.style.background,
    "color-mix(in srgb, var(--primary-color, #03a9f4) 55%, var(--card-background-color, #fff))",
    "12h -> 55% mix, exact string",
  );
  const aug25 = yearCell(el, 2026, 7, 25);
  assert.ok(!aug25.classList.contains("on"), "8-25 unmarked");
  assert.ok(aug25.classList.contains("past"), "8-25 clickable");
  el.remove();
}

// -- mark -> undo round trip (bubbled click opens the drill-down) --------
// 2026-08-05 is an ISOLATED fixture day (no day-adjacent segments), so
// the mock's push/splice mutation equals the server's create/remove and
// the 307/283 numbers are dual-engine values, not mock-only values
// (R2 [6]; see the mutation-endpoint fence in dev/mock-trip-api.mjs).
{
  const el = mountPanel(createMockHass({ trips: fixtureTrips(), now: NOW }));
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "roundtrip stats");
  const day5 = () => yearCell(el, 2026, 7, 5);
  const day5Cell = await until(() => {
    const cell = day5();
    return cell && cell.classList.contains("past") ? cell : null;
  }, "day 5 cell");
  day5Cell.click();
  await until(() => {
    const cell = day5();
    return cell && cell.classList.contains("on") ? cell : null;
  }, "day 5 marked");
  assert.equal(statNum(el, 0), "307 h", "after mark");
  assert.ok(
    el.shadowRoot.querySelector(".monthview"),
    "day click opens the month drill-down",
  );
  day5().click(); // TC: the first click on a shaded cell arms only
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "undo arming hint");
  day5().click(); // the second click confirms the undo
  await until(() => {
    const cell = day5();
    return cell && !cell.classList.contains("on") ? cell : null;
  }, "day 5 unmarked again");
  assert.equal(statNum(el, 0), "283 h", "after undo");
  assert.ok(
    el.shadowRoot.querySelector(".monthview"),
    "day click inside the open month keeps it open",
  );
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
  const day21 = await until(() => {
    const cell = yearCell(el, 2026, 7, 21);
    return cell && cell.classList.contains("on") ? cell : null;
  }, "day 21 covered cell");
  day21.click(); // TC: arms the undo confirm
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "undo arming hint");
  yearCell(el, 2026, 7, 21).click(); // confirm -> the undo POST errors
  const toast = await until(
    () => el.shadowRoot.querySelector(".toast:not(.ok)"),
    "error toast",
  );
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
  // 8/5: isolated day fence (see the round-trip block).
  el._mutate("/api/trip_count/mark_day", new Date(2026, 7, 5));
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "seq stats");
  assert.equal(statNum(el, 0), "307 h", "mutation applied");
  releaseGet(); // the stale pre-mutation GET lands now
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(
    statNum(el, 0),
    "307 h",
    "stale poll must not overwrite the mutation payload",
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
  const dayCell = (d) => yearCell(el, 2026, 7, d);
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
  ).click(); // TC: arms the undo confirm (no POST parks yet)
  (
    await until(() => {
      const cell = dayCell(24);
      return cell && cell.classList.contains("past") ? cell : null;
    }, "ooo day 24 again")
  ).click(); // confirm -> the undo POST parks
  await tick();
  assert.ok(
    pending.has("2026-08-25") && pending.has("2026-08-24"),
    "both POSTs parked",
  );
  pending.get("2026-08-24")(jsonResponse(fresh)); // later click settles first
  await until(() => statNum(el, 1).startsWith("93"), "fresh payload renders");
  assert.equal(statNum(el, 1), "93 天", "fresh payload renders exactly");
  pending.get("2026-08-25")(jsonResponse(stale)); // earlier click settles last
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(
    statNum(el, 1),
    "93 天",
    "stale mutation response must be discarded",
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
  const day5 = () => yearCell(el, 2026, 7, 5); // isolated day fence (round-trip block)
  (
    await until(() => {
      const cell = day5();
      return cell && cell.classList.contains("past") ? cell : null;
    }, "swallow day 5")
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
  assert.equal(statNum(el, 0), "307 h", "mutation still lands exactly");
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(
    statNum(el, 0),
    "307 h",
    "late poll must not discard the settled mutation",
  );
  el.remove();
}

// -- F-569: the month stat follows the expanded month (toggle semantics) -
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "f569 stats",
  );
  assert.equal(
    el.shadowRoot.querySelector(".monthview"),
    null,
    "collapsed start",
  );
  // Establish the expanded state FIRST, then navigate years via the
  // REAL prev button (panel.js:544-545). The old direct `_shiftYear(-1)`
  // call asserted a collapse that was already true (vacuous green, R2
  // [3]) and no test ever clicked the year-nav wiring.
  el._selectMonth(7); // August 2026 — the drill-down opens
  await tick();
  assert.ok(el.shadowRoot.querySelector(".monthview"), "expanded start established");
  el.shadowRoot.querySelectorAll(".yearnav button")[0].click(); // real prev
  await tick();
  assert.equal(el._viewYear, 2025, "prev button navigates to 2025");
  assert.equal(el._viewMonth, null, "the year switch collapses the drill-down");
  assert.equal(el.shadowRoot.querySelector(".monthview"), null);
  el._selectMonth(11); // December 2025 — 1 business day in the fixture.
  await tick();
  const nums = el.shadowRoot.querySelectorAll(".stat .num");
  assert.equal(nums[0].textContent, "39 h", "2025 away hours");
  assert.equal(nums[4].textContent, "1 天", "expanded-month business days");
  assert.ok(el.shadowRoot.querySelector(".monthview"), "select opens the drill-down");
  // Knockout pair in the opened December (2025-12-30..2026-01-03 trip):
  // 12-30 starts at 09:00 (top band uncovered -> ink), 12-31 is covered
  // from 00:00 (band fully covered -> knocked out to the card bg).
  const dec30 = bandCell(el, 2025, 11, 30);
  assert.ok(
    !dec30.querySelector(".bdate").classList.contains("cut"),
    "12-30 09:00 start keeps the ink date",
  );
  const dec31 = bandCell(el, 2025, 11, 31);
  assert.ok(
    dec31.querySelector(".bdate").classList.contains("cut"),
    "12-31 00:00 full cover knocks the date out",
  );
  el._selectMonth(11); // toggling the same month collapses it again
  assert.equal(
    el.shadowRoot.querySelector(".monthview"),
    null,
    "toggle collapses the drill-down",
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
  const day21 = () => yearCell(el, 2026, 7, 21);
  (
    await until(() => {
      const cell = day21();
      return cell && cell.classList.contains("on") ? cell : null;
    }, "f570 covered cell")
  ).click(); // TC: arms the undo confirm
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "f570 arming hint");
  (
    await until(() => {
      const cell = day21();
      return cell && cell.classList.contains("on") ? cell : null;
    }, "f570 covered cell again")
  ).click(); // confirm -> the undo POST parks mid-flight now
  await tick();
  el._refresh(); // an in-flight poll with the LATER poll number
  await tick();
  releasePost(); // the POST settles with the error
  await until(
    () => el.shadowRoot.querySelector(".toast:not(.ok)"),
    "f570 error toast",
  );
  releaseGet(); // the stale pre-mutation poll lands AFTER the failure
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.ok(postSettled, "the POST must have settled with the error");
  assert.ok(
    el.shadowRoot.querySelector(".toast"),
    "error toast must survive a stale poll (F-570)",
  );
  el.remove();
}

// -- shaded-cell undo needs a double click (R1 #3, R1-fix TC) --------------
// 2024-09-15 (0.33h groceries, no judge day) is shaded and clickable:
// the first click must NOT POST (arm + hint toast), a successful
// refresh must disarm, and the second consecutive click must POST
// exactly once and land. M6: disabling the confirm branch turns this
// block red.
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  let posts = 0;
  const el = mountPanel({
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (opts.method) posts += 1;
      return mock.fetchWithAuth(url, opts);
    },
  });
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "tc stats");
  el._viewYear = 2024; // hours-only year (F-584 union keeps it reachable)
  el._render();
  await tick();
  const sep15 = () => yearCell(el, 2024, 8, 15);
  (
    await until(() => {
      const cell = sep15();
      return cell && cell.classList.contains("on") ? cell : null;
    }, "tc shaded cell")
  ).click();
  await tick();
  assert.equal(posts, 0, "first click must not POST");
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "arming hint toast");
  assert.ok(
    sep15().title.includes("再点一次确认撤销"),
    "shaded hover title promises the confirm step (R2 [2])",
  );
  // A successful refresh disarms the pending confirm (hint cleared too).
  await el._refresh();
  assert.equal(el.shadowRoot.querySelector(".toast"), null, "refresh clears the hint");
  sep15().click();
  await tick();
  assert.equal(posts, 0, "refresh must disarm the armed undo");
  sep15().click(); // second consecutive click: confirm
  await until(() => {
    const cell = sep15();
    return cell && !cell.classList.contains("on") ? cell : null;
  }, "tc undone");
  assert.equal(posts, 1, "confirm click POSTs exactly once");
  el.remove();
}

// -- armed undo dies with EVERY toast write (R2 [1], R2-fix M10) ----------
// R1-fix TC cleared the armed undo only on the refresh-success path;
// three residual paths (mark success, mutation failure, refresh
// failure) replaced or cleared the hint toast while the armed state
// survived — the next single click then deleted the day without any
// confirmation. Each stage mounts its own element; mutations M10a/b/c
// remove ONE paired clear each in panel.js and turn exactly the
// matching stage red.
{
  // stage a — mark success: marking ANOTHER cell must disarm.
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  let posts = 0;
  const el = mountPanel({
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (opts.method) posts += 1;
      return mock.fetchWithAuth(url, opts);
    },
  });
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "m10a stats");
  el._viewYear = 2024;
  el._render();
  await tick();
  const sep15 = () => yearCell(el, 2024, 8, 15);
  const jan10 = () => yearCell(el, 2024, 0, 10); // isolated grey day
  (
    await until(() => {
      const cell = sep15();
      return cell && cell.classList.contains("on") ? cell : null;
    }, "m10a shaded cell")
  ).click(); // arm: no POST
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "m10a arming hint");
  (
    await until(() => {
      const cell = jan10();
      return cell && cell.classList.contains("past") && !cell.classList.contains("on")
        ? cell
        : null;
    }, "m10a grey cell")
  ).click(); // mark 2024-01-10 -> success POST
  await until(() => {
    const cell = jan10();
    return cell && cell.classList.contains("on") ? cell : null;
  }, "m10a marked");
  assert.equal(posts, 1, "the mark settled exactly once");
  sep15().click(); // single click on the shaded cell
  await tick();
  assert.equal(posts, 1, "mark on another cell must disarm the armed undo");
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "m10a re-armed hint");
  sep15().click(); // confirm
  await until(() => {
    const cell = sep15();
    return cell && !cell.classList.contains("on") ? cell : null;
  }, "m10a undone");
  assert.equal(posts, 2, "the confirm click POSTs exactly once");
  el.remove();
}
{
  // stage b — mutation failure: the error toast replaces the hint.
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  let posts = 0;
  const el = mountPanel({
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (opts.method) {
        posts += 1;
        return new Response(
          JSON.stringify({ ok: false, error_key: "undo_day_in_open_trip" }),
          { status: 400, headers: { "Content-Type": "application/json" } },
        );
      }
      return mock.fetchWithAuth(url, opts);
    },
  });
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "m10b stats");
  el._viewYear = 2024;
  el._render();
  await tick();
  const sep15 = () => yearCell(el, 2024, 8, 15);
  const jan10 = () => yearCell(el, 2024, 0, 10); // isolated grey day
  (
    await until(() => {
      const cell = sep15();
      return cell && cell.classList.contains("on") ? cell : null;
    }, "m10b shaded cell")
  ).click(); // arm: no POST
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "m10b arming hint");
  jan10().click(); // the mark POST fails -> error toast replaces the hint
  await until(() => el.shadowRoot.querySelector(".toast:not(.ok)"), "m10b error toast");
  assert.equal(posts, 1, "the failed mark POSTed exactly once");
  sep15().click(); // single click on the shaded cell
  await tick();
  assert.equal(posts, 1, "a failed mutation must disarm the armed undo");
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "m10b re-armed hint");
  el.remove();
}
{
  // stage c — refresh failure: a failed poll kills the hint too.
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  let posts = 0;
  const el = mountPanel({
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (opts.method) posts += 1;
      return mock.fetchWithAuth(url, opts);
    },
  });
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "m10c stats");
  el._viewYear = 2024;
  el._render();
  await tick();
  const sep15 = () => yearCell(el, 2024, 8, 15);
  (
    await until(() => {
      const cell = sep15();
      return cell && cell.classList.contains("on") ? cell : null;
    }, "m10c shaded cell")
  ).click(); // arm: no POST
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "m10c arming hint");
  el.hass = {
    language: "zh-Hans",
    fetchWithAuth(url, opts = {}) {
      if (opts.method) posts += 1;
      return Promise.reject(new Error("poll failed"));
    },
  };
  await el._refresh(); // the poll fails -> error toast replaces the hint
  await until(() => el.shadowRoot.querySelector(".toast:not(.ok)"), "m10c error toast");
  sep15().click(); // single click on the shaded cell
  await tick();
  assert.equal(posts, 0, "a failed refresh must disarm the armed undo");
  await until(() => el.shadowRoot.querySelector(".toast.ok"), "m10c re-armed hint");
  el.remove();
}

// -- continuous heat depth mapping (replaces the F-588 tiers) -------------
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
  el._viewMonth = null;
  el._render();
  await tick();
  const nums = el.shadowRoot.querySelectorAll(".stat .num");
  assert.equal(nums[0].textContent, "8.33 h", "2024 away hours");
  assert.equal(nums[1].textContent, "0 天", "2024 business days");
  // Depth = 10 + 90×min(h,24)/24: 2h -> 17.5%, 6h -> 32.5%.
  const mar5 = yearCell(el, 2024, 2, 5); // 2024-03-05, 2h
  assert.ok(mar5.classList.contains("on"), "2024-03-05 shaded");
  assert.equal(
    mar5.style.background,
    "color-mix(in srgb, var(--primary-color, #03a9f4) 17.5%, var(--card-background-color, #fff))",
    "2h -> 17.5% mix, exact string",
  );
  const jun10 = yearCell(el, 2024, 5, 10); // 2024-06-10, 6h
  assert.ok(jun10.classList.contains("on"), "2024-06-10 shaded");
  assert.equal(
    jun10.style.background,
    "color-mix(in srgb, var(--primary-color, #03a9f4) 32.5%, var(--card-background-color, #fff))",
    "6h -> 32.5% mix, exact string",
  );
  // The clamp endpoint hits on 2026 data: 10h -> 47.5%, 24h -> 100%.
  el._viewYear = 2026;
  el._viewMonth = 8; // September
  el._render();
  await tick();
  const sep1 = yearCell(el, 2026, 8, 1); // 10h
  assert.equal(
    sep1.style.background,
    "color-mix(in srgb, var(--primary-color, #03a9f4) 47.5%, var(--card-background-color, #fff))",
    "10h -> 47.5% mix, exact string",
  );
  const aug21 = yearCell(el, 2026, 7, 21); // 24h
  assert.equal(
    aug21.style.background,
    "color-mix(in srgb, var(--primary-color, #03a9f4) 100%, var(--card-background-color, #fff))",
    "24h -> 100% mix, exact string",
  );
  // The five stat labels carry the two-layer split (label order nail).
  const labels = [...el.shadowRoot.querySelectorAll(".stat .lbl")].map(
    (n) => n.textContent,
  );
  assert.deepEqual(labels, [
    "2026 年离家小时",
    "2026 年出差天数",
    "2026 年出差次数",
    "累计最长单次",
    "2026 年 9 月出差天数",
  ]);
  el.remove();
}

// -- week-band month detail (replaces the F-620 stripe month view) --------
// TZ premise: the runner runs with TZ=Asia/Shanghai (CI env; the dev
// machine is +08:00). _daySlices renders in the browser's local zone by
// design (documented shortcut in panel.js).
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "band stats",
  );
  el._selectMonth(8); // September 2026
  await tick();
  const mv = el.shadowRoot.querySelector(".monthview");
  assert.ok(mv, "drill-down renders");
  assert.ok(
    mv.querySelector(".mvhead").textContent.includes("2026 年 9 月"),
    "month caption",
  );
  // No side axis and no old per-day stripe rows.
  assert.equal(el.shadowRoot.querySelector(".houraxis"), null, "no hour side axis");
  assert.equal(el.shadowRoot.querySelector(".dayrow"), null, "old stripe rows are gone");
  // Single weekday header row at the top of the detail.
  const dows = mv.querySelectorAll(".mvgrid .dow");
  assert.equal(dows.length, 7, "one weekday header row");
  assert.deepEqual(
    [...dows].map((s) => s.textContent),
    ["日", "一", "二", "三", "四", "五", "六"],
  );
  const firstDow = new Date(2026, 8, 1).getDay();
  const boxes = mv.querySelectorAll(".bandcell");
  assert.equal(boxes.length, firstDow + 30, "leading pads + 30 day boxes");
  // 9/1: the open segment covers 00:00-10:00 -> one fill from midnight
  // spanning 10/24 of the bar, date knocked out, hover hint "10 小时".
  const sep1 = bandCell(el, 2026, 8, 1);
  const sep1fills = sep1.querySelectorAll(".bandfill");
  assert.equal(sep1fills.length, 1, "9/1 has one fill");
  assert.equal(sep1fills[0].style.top, "0%", "fill starts at midnight");
  assert.equal(sep1fills[0].style.height, "41.67%", "fill spans 10h of 24h");
  assert.ok(sep1.querySelector(".bdate").classList.contains("cut"), "9/1 date knocked out");
  assert.equal(sep1.title, "10 小时", "hover hint is the bare hour count");
  // 9/2: dark cell, ink date, zero-hour hint.
  const sep2 = bandCell(el, 2026, 8, 2);
  assert.equal(sep2.querySelectorAll(".bandfill").length, 0, "9/2 has no fill");
  assert.ok(!sep2.querySelector(".bdate").classList.contains("cut"), "9/2 date stays ink");
  assert.equal(sep2.title, "0 小时", "zero-hour hint");
  // August: 8/20 starts at 08:00 (fill at 33.33%, top band uncovered ->
  // ink date), 8/21 is covered from 00:00 (knocked out).
  el._selectMonth(7);
  await tick();
  const aug20 = bandCell(el, 2026, 7, 20);
  const aug20fills = aug20.querySelectorAll(".bandfill");
  assert.equal(aug20fills.length, 1, "8/20 has one fill");
  assert.equal(aug20fills[0].style.top, "33.33%", "8/20 fill starts 08:00");
  assert.ok(
    !aug20.querySelector(".bdate").classList.contains("cut"),
    "8/20 08:00 start keeps the ink date",
  );
  const aug21 = bandCell(el, 2026, 7, 21);
  assert.ok(
    aug21.querySelector(".bdate").classList.contains("cut"),
    "8/21 00:00 cover knocks the date out",
  );
  el.remove();
}

// -- knockout threshold boundary nails (R1 #2, R1-fix TB) ------------------
// The fixture's 2023 pair pins BOTH knockout constants (every other case
// only exercises the 0%/100% endpoints): 2023-05-10 (00:00-03:36, 3.6h)
// fully covers the 0-3.5h band -> cut; 2023-05-11 (00:00-03:24, 3.4h)
// leaves the last 0.1h uncovered -> ink. KNOCKOUT_MIN_COVER moving off
// 1.0 turns 5-11 red (M1); BAND_H below 3.4h turns 5-11 red (M2) and
// above 3.6h turns 5-10 red (M3).
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "knockout stats",
  );
  el._viewYear = 2023;
  el._viewMonth = 4; // May: the drill-down renders the band cells
  el._render();
  await tick();
  const may10 = bandCell(el, 2023, 4, 10);
  assert.ok(
    may10.querySelector(".bdate").classList.contains("cut"),
    "3.6h fully covers the 0-3.5h band -> cut",
  );
  const may11 = bandCell(el, 2023, 4, 11);
  assert.ok(
    !may11.querySelector(".bdate").classList.contains("cut"),
    "3.4h leaves 0.1h of the band uncovered -> stays ink",
  );
  el.remove();
}

// -- unparseable segments warn instead of failing silently (R1 #5, TD-2) ---
// The mock passes unknown segments through verbatim, so trips with a
// corrupt start / corrupt end string reach _parseSegments untouched.
// M8: removing the start warn turns this block red; M15a: removing the
// end warn / M15b: removing the whole end branch — each turns the end
// asserts red. M9 follows in the next block.
{
  const badTrips = [
    ...fixtureTrips(),
    { start: "2026-08-05Tgarbage", end: "2026-08-06T10:00:00+08:00" },
    // R2 [5]: the corrupt-END branch (panel.js:278-283) had zero nails —
    // the only injected corruption was a bad START, so deleting the end
    // warn or the whole end branch stayed green.
    { start: "2026-08-05T00:00:00+08:00", end: "2026-08-06Tgarbage" },
  ];
  const mock = createMockHass({ trips: badTrips, now: NOW });
  const el = mountPanel(mock);
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "warn stats");
  const warnings = [];
  const origWarn = console.warn;
  console.warn = (...args) => warnings.push(args.map(String).join(" "));
  try {
    el._selectMonth(7); // August 2026: the detail parses payload.trips
    await tick();
  } finally {
    console.warn = origWarn;
  }
  assert.ok(
    warnings.some((w) => w.includes("2026-08-05Tgarbage")),
    "unparseable start must warn with the raw value",
  );
  assert.ok(
    warnings.some((w) => w.includes("2026-08-06Tgarbage")),
    "unparseable end must warn with the raw value (R2 [5])",
  );
  assert.equal(
    bandCell(el, 2026, 7, 5).querySelectorAll(".bandfill").length,
    0,
    "unparseable end renders no bar",
  );
  // The good segments of the same month still render their fills.
  const aug20 = bandCell(el, 2026, 7, 20);
  assert.ok(
    aug20.querySelectorAll(".bandfill").length >= 1,
    "good segments still render",
  );
  el.remove();
}

// -- year eviction also collapses the drill-down (R1 #6, TD-3) -------------
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "evict stats");
  el._viewYear = 2024; // hours-only year: reachable via the F-584 union…
  el._viewMonth = 2;
  // …then evict it: with years_hours emptied, 2024 drops out of
  // _yearsAvailable (the fixture `years` never contained it) and the
  // render must reset BOTH the year and the expanded month — the old
  // reset kept _viewMonth and drilled into "current year + stale month".
  el._payload = { ...el._payload, years_hours: {} };
  el._render();
  await tick();
  assert.equal(el._viewYear, 2026, "year resets to the payload-now year");
  assert.equal(el._viewMonth, null, "the drill-down collapses with the year");
  assert.equal(
    el.shadowRoot.querySelector(".monthview"),
    null,
    "no month detail after the eviction reset",
  );
  el.remove();
}

// -- block click toggles the drill-down -----------------------------------
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(
    () => el.shadowRoot && el.shadowRoot.querySelector(".stats"),
    "toggle stats",
  );
  const block = el.shadowRoot.querySelectorAll(".monthblock")[8];
  block.click(); // target = the block itself -> toggle opens
  assert.ok(el.shadowRoot.querySelector(".monthview"), "block click opens");
  // The first click re-rendered the whole grid (replaceChildren), so the
  // stale `block` reference is DETACHED — jsdom still dispatches clicks
  // on detached nodes, making the old second click prove nothing about
  // the live wiring (R2 [4]). Must click the LIVE re-rendered node.
  el.shadowRoot.querySelectorAll(".monthblock")[8].click(); // toggle closes
  assert.equal(
    el.shadowRoot.querySelector(".monthview"),
    null,
    "block click toggles closed",
  );
  el.remove();
}

// -- server-side merge/split rendering truth (R2 [6], direct payload) -----
// The mock's mutation endpoints are isolated-day only (fence in
// dev/mock-trip-api.mjs), so the day-adjacent merge/split semantics
// never reach a DOM test through the mock. This block injects the
// VERIFIED post-undo payload shape directly (probe-b131r2-server-mutate
// re-run against logic.py: mark 8/25 merges the 8/20-24 + 8/26 segments
// into 8/20 08:00 -> 8/26 20:00; undo 8/25 splits it into 8/24
// 23:59:59.999999 (microsecond tail) + 8/26 00:00 -> 20:00; years
// 13 -> 12). Constants are data from the probe run, not a JS
// re-derivation (F-645: no copied formula).
{
  const mock = createMockHass({ trips: fixtureTrips(), now: NOW });
  const el = mountPanel(mock);
  await until(() => el.shadowRoot && el.shadowRoot.querySelector(".stats"), "split stats");
  el._payload = {
    ok: true,
    now: NOW,
    trips: [
      { start: "2026-08-20T08:00:00+08:00", end: "2026-08-24T23:59:59.999999+08:00" },
      { start: "2026-08-26T00:00:00+08:00", end: "2026-08-26T20:00:00+08:00" },
    ],
    cleanable: false,
    cleanable_until: null,
    years: { 2026: 5 },
    months: { 2026: { 8: 5 } },
    trips_per_year: { 2026: 1 },
    trip_count: 1,
    longest: {
      start: "2026-08-20T08:00:00+08:00",
      end: "2026-08-24T23:59:59.999999+08:00",
      days: 4,
    },
    open_trip: null,
    day_n: null,
    hours: {
      "2026-08-20": 16,
      "2026-08-21": 24,
      "2026-08-22": 24,
      "2026-08-23": 24,
      "2026-08-24": 24,
      "2026-08-26": 20,
    }, // 8-25 has NO key: the split reopened the gap day
    years_hours: { 2026: 132 }, // 16 + 24*4 + 20
  };
  el._render();
  await tick();
  // Year grid: the gap day is unshaded; the split tails render at the
  // probed depths (24h -> 100% mix, 20h -> 10 + 90*20/24 = 85%).
  assert.ok(
    !yearCell(el, 2026, 7, 25).classList.contains("on"),
    "8-25 gap day unshaded after the split",
  );
  const aug24 = yearCell(el, 2026, 7, 24);
  assert.ok(aug24.classList.contains("on"), "8-24 split tail shaded");
  assert.equal(
    aug24.style.background,
    "color-mix(in srgb, var(--primary-color, #03a9f4) 100%, var(--card-background-color, #fff))",
    "24h split tail -> 100% mix",
  );
  const aug26 = yearCell(el, 2026, 7, 26);
  assert.ok(aug26.classList.contains("on"), "8-26 split tail shaded");
  assert.equal(
    aug26.style.background,
    "color-mix(in srgb, var(--primary-color, #03a9f4) 85%, var(--card-background-color, #fff))",
    "20h split tail -> 85% mix",
  );
  // Month detail: the gap day has zero fills; each split tail renders a
  // single fill with the probed geometry (8-24 full day incl. the
  // microsecond tail, 8-26 midnight-to-20:00 = 83.33% of the bar).
  el._selectMonth(7); // August 2026
  await tick();
  assert.equal(
    bandCell(el, 2026, 7, 25).querySelectorAll(".bandfill").length,
    0,
    "8-25 renders zero fills after the split",
  );
  const fills24 = bandCell(el, 2026, 7, 24).querySelectorAll(".bandfill");
  assert.equal(fills24.length, 1, "8-24 single fill");
  assert.equal(fills24[0].style.top, "0%", "8-24 fill starts at midnight");
  assert.equal(fills24[0].style.height, "100%", "8-24 fill covers the day");
  assert.ok(
    bandCell(el, 2026, 7, 24).querySelector(".bdate").classList.contains("cut"),
    "8-24 full-day tail knocks the date out",
  );
  const fills26 = bandCell(el, 2026, 7, 26).querySelectorAll(".bandfill");
  assert.equal(fills26.length, 1, "8-26 single fill");
  assert.equal(fills26[0].style.top, "0%", "8-26 fill starts at midnight");
  assert.equal(fills26[0].style.height, "83.33%", "8-26 fill spans 20h of 24h");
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
