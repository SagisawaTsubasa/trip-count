/**
 * Trip Count Lovelace card — 出差天数统计迷你年历卡 (trip-count-card).
 *
 * Zero-build vanilla Lovelace custom card (stable public card contract:
 * setConfig / set hass / getCardSize). Reads the same REST payload as
 * the FumihaHub panel (GET /api/trip_count/data via hass.fetchWithAuth),
 * so card, panel and sensors share one derivation pipeline in web.py.
 *
 * Register as a Lovelace resource:
 *   URL: /trip_count/www/trip-count-card.js   Type: JavaScript Module
 * and use in a manual card:
 *   type: custom:trip-count-card
 *   title: 出差天数统计        (optional)
 *   year: 2026                (optional, defaults to the current year)
 */

const API_DATA = "/api/trip_count/data";
const FETCH_THROTTLE_MS = 60000;

const MONTH_NAMES = [
  "1", "2", "3", "4", "5", "6",
  "7", "8", "9", "10", "11", "12",
];

const STYLE = `
  :host { display: block; }
  ha-card {
    background: var(--card-background-color, #fff);
    border-radius: var(--ha-card-border-radius, 12px);
    padding: 12px 16px;
    box-shadow: var(--ha-card-box-shadow, var(--shadow-2dp, 0 2px 2px rgba(0,0,0,.14)));
    font: 13px/1.5 var(--paper-font-body1_-_font-family, sans-serif);
    color: var(--primary-text-color, #212121);
    cursor: pointer;
  }
  .head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
  .head .title { font-size: 15px; font-weight: 600; }
  .badge {
    font-size: 11px; padding: 1px 9px; border-radius: 9px;
    background: var(--primary-color, #03a9f4); color: #fff;
  }
  .badge.off { background: var(--disabled-text-color, #9e9e9e); }
  .big { margin-left: auto; font-size: 22px; font-weight: 600; font-variant-numeric: tabular-nums; }
  .big small { font-size: 11px; font-weight: 400; color: var(--secondary-text-color, #727272); }
  .grid { display: flex; gap: 2px; margin-top: 10px; }
  .monthcol { display: flex; flex-direction: column; gap: 1px; flex: 1; min-width: 0; }
  .monthcol .mhead {
    font-size: 9px; text-align: center; color: var(--secondary-text-color, #727272);
  }
  .daycell {
    height: 8px; border-radius: 1px;
    background: var(--divider-color, #e0e0e0); opacity: 0.5;
  }
  .daycell.past { opacity: 1; }
  .daycell.on { background: var(--primary-color, #03a9f4); }
  /* Away-hours heat tiers (two-layer model); the three-class selector
     outranks .past/.daycell so the tier opacity always wins. */
  .daycell.on.lvl1 { opacity: 0.35; }
  .daycell.on.lvl2 { opacity: 0.55; }
  .daycell.on.lvl3 { opacity: 0.78; }
  .daycell.on.lvl4 { opacity: 1; }
  .daycell.today { outline: 1px solid var(--accent-color, #ff9800); }
  .foot {
    display: flex; gap: 14px; margin-top: 8px;
    font-size: 11px; color: var(--secondary-text-color, #727272);
    font-variant-numeric: tabular-nums;
  }
  .err { color: var(--error-color, #db4437); font-size: 12px; }
`;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function isoOf(d) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// Away-hours opacity tier; thresholds in hours (same rule as the panel).
function hourLevel(hours) {
  if (hours >= 12) return "lvl4";
  if (hours >= 8) return "lvl3";
  if (hours >= 4) return "lvl2";
  return "lvl1";
}

class TripCountCard extends HTMLElement {
  constructor() {
    super();
    this._config = null;
    this._hass = null;
    this._payload = null; // single data source (same R1 rule as the panel)
    this._error = null;
    this._lastFetch = 0;
    this._root = this.attachShadow({ mode: "open" });
  }

  setConfig(config) {
    if (!config || typeof config !== "object") {
      throw new Error("trip-count-card: 无效配置");
    }
    if (config.year !== undefined && !Number.isInteger(config.year)) {
      throw new Error("trip-count-card: year 必须是整数年份");
    }
    this._config = config;
    this._render();
  }

  set hass(value) {
    this._hass = value;
    // Lovelace pushes a new hass object on every state change; throttle
    // REST fetches so a dashboard-full of cards cannot hammer the view.
    if (this.isConnected && Date.now() - this._lastFetch >= FETCH_THROTTLE_MS) {
      this._refresh();
    }
  }

  get hass() {
    return this._hass;
  }

  getCardSize() {
    return 4;
  }

  connectedCallback() {
    this._render();
    if (this._hass) this._refresh();
  }

  async _refresh() {
    if (!this._hass || !this._hass.fetchWithAuth) return;
    this._lastFetch = Date.now();
    try {
      const response = await this._hass.fetchWithAuth(API_DATA);
      const payload = await response.json().catch(() => null);
      if (!response.ok || !payload || !payload.ok) {
        throw new Error(payload && payload.error ? payload.error : `HTTP ${response.status}`);
      }
      this._payload = payload;
      this._error = null;
    } catch (err) {
      // Keep the last good payload rendered; surface the failure loudly.
      this._error = (err && err.message) || String(err);
    }
    this._render();
  }

  _render() {
    const style = document.createElement("style");
    style.textContent = STYLE;
    this._root.replaceChildren(style, el("ha-card"));
    const card = this._root.querySelector("ha-card");
    const title = (this._config && this._config.title) || "出差天数统计";
    if (!this._payload) {
      if (this._error) {
        card.append(el("div", "err", "卡片加载失败：" + this._error));
      } else {
        card.append(el("div", null, title));
        card.append(el("div", "foot", "正在加载…"));
      }
      return;
    }
    const now = new Date(this._payload.now);
    const year = (this._config && this._config.year) || now.getFullYear();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());

    const head = el("div", "head");
    head.append(el("span", "title", title));
    if (this._payload.open_trip) {
      head.append(el("span", "badge", `第 ${this._payload.day_n} 天`));
    } else {
      head.append(el("span", "badge off", "在家"));
    }
    const big = el("div", "big");
    const days = (this._payload.years && this._payload.years[year]) || 0;
    big.textContent = days;
    big.append(el("small", null, ` 天 / ${year}`));
    head.append(big);
    card.append(head);

    const grid = el("div", "grid");
    for (let m = 0; m < 12; m++) {
      const col = el("div", "monthcol");
      col.append(el("div", "mhead", MONTH_NAMES[m]));
      for (let d = 1; d <= 31; d++) {
        const day = new Date(year, m, d);
        if (day.getMonth() !== m) {
          const pad = el("div", "daycell");
          pad.style.visibility = "hidden";
          col.append(pad);
          continue;
        }
        const cell = el("div", "daycell");
        const away = (this._payload.hours || {})[isoOf(day)] || 0;
        if (away > 0) {
          cell.classList.add("on");
          cell.classList.add(hourLevel(away));
          // The 8px cells have no legend; the hours ride the title.
          cell.title = `${isoOf(day)} · 离家 ${away} 小时`;
        }
        if (day.getTime() === today.getTime()) cell.classList.add("today");
        if (day <= today) cell.classList.add("past");
        col.append(cell);
      }
      grid.append(col);
    }
    card.append(grid);

    const foot = el("div", "foot");
    const tripsThisYear = (this._payload.trips_per_year && this._payload.trips_per_year[year]) || 0;
    const longest = this._payload.longest ? this._payload.longest.days : 0;
    foot.append(el("span", null, `出差 ${tripsThisYear} 次`));
    foot.append(el("span", null, `最长 ${longest} 天`));
    if (this._error) {
      foot.append(el("span", "err", `刷新失败：${this._error}`));
    }
    card.append(foot);
  }
}

// Guard against a second module execution (Lovelace re-imports the
// resource URL after an upgrade): redefining an element throws
// NotSupportedError and the import fails, leaving dashboards on the
// stale old code (R1 #5).
if (!customElements.get("trip-count-card")) {
  customElements.define("trip-count-card", TripCountCard);
  // Lovelace window card registration (lets the card appear in the card
  // picker when loaded as a JavaScript Module resource); same guard — a
  // second module copy must not push a duplicate entry either.
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "trip-count-card",
    name: "Trip Count 出差天数统计",
    description: "出差天数迷你年历热力图（读取 trip_count REST API）",
  });
}
