/**
 * Parity nail between the server's marked-day derivation and the two JS
 * re-implementations (trip-viz-124 R1 #6).
 *
 * logic.iter_marked_dates (via tests/fixtures/marked-days.json, generated
 * by tests/gen_day_fixture.py) is the single source of truth for "which
 * calendar days a segment covers"; panel.js _dayCovered and
 * www/trip-count-card.js _dayCovered must agree with it for every scanned
 * day, including the open segment extending through `now`.
 *
 * Runs without a DOM: panel.js and card.js are imported with minimal
 * globals (a customElements stub — the definitions are never rendered)
 * and _dayCovered is called on prototype instances.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, "..", "..");
const fixturePath = path.join(repo, "tests", "fixtures", "marked-days.json");
const fixture = JSON.parse(readFileSync(fixturePath, "utf8"));

globalThis.window = globalThis;
globalThis.HTMLElement = class HTMLElement {};
globalThis.customElements = {
  _registry: new Map(),
  get(name) {
    return this._registry.get(name);
  },
  define(name, ctor) {
    this._registry.set(name, ctor);
  },
};

const panelUrl = pathToFileURL(
  path.join(repo, "custom_components", "trip_count", "static", "panel.js"),
);
const cardUrl = pathToFileURL(
  path.join(repo, "custom_components", "trip_count", "www", "trip-count-card.js"),
);
await import(panelUrl.href);
await import(cardUrl.href);

const panelInstance = Object.create(
  globalThis.customElements.get("trip-count-page").prototype,
);
const cardInstance = Object.create(
  globalThis.customElements.get("trip-count-card").prototype,
);

const now = new Date(fixture.now);
panelInstance._payload = { trips: fixture.trips, now: fixture.now };
cardInstance._payload = { trips: fixture.trips, now: fixture.now };
const segs = panelInstance._parseSegments();

const marked = new Set(fixture.marked_days);
const pad = (n) => String(n).padStart(2, "0");
const isoOf = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

let checked = 0;
for (
  let day = new Date(2025, 11, 25);
  day <= new Date(2026, 8, 10);
  day.setDate(day.getDate() + 1)
) {
  const local = new Date(day.getFullYear(), day.getMonth(), day.getDate());
  const iso = isoOf(local);
  const expected = marked.has(iso);
  assert.equal(
    panelInstance._dayCovered(segs, local, now),
    expected,
    `panel _dayCovered disagrees at ${iso}`,
  );
  assert.equal(
    cardInstance._dayCovered(local, now),
    expected,
    `card _dayCovered disagrees at ${iso}`,
  );
  checked += 1;
}

assert.ok(marked.size > 0, "fixture must mark days");
assert.ok(checked > 250, `parity scan too short: ${checked} days`);
console.log(`day-parity OK: ${checked} days scanned, ${marked.size} marked`);
