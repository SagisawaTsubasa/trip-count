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

const head1 = await until(
  () => defaultCard.shadowRoot && defaultCard.shadowRoot.querySelector(".head"),
  "default head",
);
assert.equal(head1.querySelector(".title").textContent, "出差天数统计");
assert.equal(head1.querySelector(".badge").textContent, "第 5 天");
assert.ok(
  defaultCard.shadowRoot.querySelector(".big").textContent.startsWith("14"),
  "big number is the year total",
);
assert.equal(
  defaultCard.shadowRoot.querySelectorAll(".daycell.on").length,
  14,
  "marked cells of 2026",
);
const foot = defaultCard.shadowRoot.querySelector(".foot").textContent;
assert.ok(foot.includes("出差 3 次"), `foot trips: ${foot}`);
assert.ok(foot.includes("最长 5 天"), `foot longest: ${foot}`);

const head2 = await until(
  () => customCard.shadowRoot && customCard.shadowRoot.querySelector(".head"),
  "custom head",
);
assert.equal(head2.querySelector(".title").textContent, "2026 出差");

document.body.removeChild(defaultCard);
document.body.removeChild(customCard);
console.log("card DOM regressions OK");
