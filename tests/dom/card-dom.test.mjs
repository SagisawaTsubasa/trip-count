/**
 * DOM regression for the trip_count Lovelace card (trip-viz-124 R1 #7).
 *
 * Runs the production www/trip-count-card.js in jsdom against the shared
 * mock REST API with the committed fixture segments: initial load for
 * the default and custom configs, the open-trip badge, the marked cells
 * of the rendered year and the footer stats.
 */
import assert from "node:assert/strict";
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

const { createMockHass } = await import(
  pathToFileURL(path.join(repo, "dev", "mock-trip-api.mjs")).href
);
await import(
  pathToFileURL(
    path.join(repo, "custom_components", "trip_count", "www", "trip-count-card.js"),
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

const mock = createMockHass({
  trips: fixture.trips,
  now: "2026-09-01T10:00:00+08:00",
});

const defaultCard = document.createElement("trip-count-card");
defaultCard.setConfig({ type: "custom:trip-count-card" });
document.body.appendChild(defaultCard);
defaultCard.hass = mock;

const customCard = document.createElement("trip-count-card");
customCard.setConfig({
  type: "custom:trip-count-card",
  title: "2026 出差",
  year: 2026,
});
document.body.appendChild(customCard);
customCard.hass = mock;

// F-568: the year pin needs a DIFFERENT year than the fixture's other
// data to have any discriminating power — 2025 holds exactly 1 business
// day and 2 away-hours days, so a card silently rendering the current
// year (or the raw marked-days count) fails here.
const card2025 = document.createElement("trip-count-card");
card2025.setConfig({
  type: "custom:trip-count-card",
  title: "2025 出差",
  year: 2025,
});
document.body.appendChild(card2025);
card2025.hass = mock;

const head1 = await until(
  () => defaultCard.shadowRoot && defaultCard.shadowRoot.querySelector(".head"),
  "default head",
);
assert.equal(head1.querySelector(".title").textContent, "出差天数统计");
assert.equal(head1.querySelector(".badge").textContent, "第 5 天");
assert.ok(
  defaultCard.shadowRoot.querySelector(".big").textContent.startsWith("11"),
  "big number is the business-day total (two-layer)",
);
assert.equal(
  defaultCard.shadowRoot.querySelectorAll(".daycell.on").length,
  14,
  "away-hours cells of 2026",
);
const foot = defaultCard.shadowRoot.querySelector(".foot").textContent;
assert.ok(foot.includes("出差 2 次"), `foot trips: ${foot}`);
assert.ok(foot.includes("最长 4 天"), `foot longest: ${foot}`);

const head2 = await until(
  () => customCard.shadowRoot && customCard.shadowRoot.querySelector(".head"),
  "custom head",
);
assert.equal(head2.querySelector(".title").textContent, "2026 出差");

const head3 = await until(
  () => card2025.shadowRoot && card2025.shadowRoot.querySelector(".head"),
  "2025 head",
);
assert.equal(head3.querySelector(".title").textContent, "2025 出差");
assert.ok(
  card2025.shadowRoot.querySelector(".big").textContent.includes("1 天 / 2025"),
  "2025 big is 1 business day (F-568 discrimination)",
);
assert.equal(
  card2025.shadowRoot.querySelectorAll(".daycell.on").length,
  2,
  "2025 away-hours cells (12-30, 12-31)",
);
const foot3 = card2025.shadowRoot.querySelector(".foot").textContent;
assert.ok(foot3.includes("出差 1 次"), `2025 foot trips: ${foot3}`);
assert.ok(foot3.includes("最长 4 天"), `2025 foot longest: ${foot3}`);

const card2024 = document.createElement("trip-count-card");
card2024.setConfig({
  type: "custom:trip-count-card",
  title: "2024 离家",
  year: 2024,
});
document.body.appendChild(card2024);
card2024.hass = mock;

const head4 = await until(
  () => card2024.shadowRoot && card2024.shadowRoot.querySelector(".head"),
  "2024 head",
);
assert.equal(head4.querySelector(".title").textContent, "2024 离家");
assert.ok(
  card2024.shadowRoot.querySelector(".big").textContent.includes(
    "0 天 / 2024"
  ),
  "2024 big is 0 business days (hours-only year, F-584)",
);
assert.equal(
  card2024.shadowRoot.querySelectorAll(".daycell.on").length,
  3,
  "2024 away-hours cells",
);
assert.ok(
  card2024.shadowRoot.querySelector(".daycell.on.lvl1"),
  "lvl1 tier present in 2024 (2h/0.33h)",
);
assert.ok(
  card2024.shadowRoot.querySelector(".daycell.on.lvl2"),
  "lvl2 tier present in 2024 (6h)",
);
const foot4 = card2024.shadowRoot.querySelector(".foot").textContent;
assert.ok(foot4.includes("出差 0 次"), `2024 foot trips: ${foot4}`);

document.body.removeChild(defaultCard);
document.body.removeChild(customCard);
document.body.removeChild(card2025);
document.body.removeChild(card2024);
console.log("card DOM regressions OK");
