/**
 * Trip Count panel page — 出差天数统计面板 (trip-count-page).
 *
 * Zero-build vanilla Web Component served from static/, mounted by the
 * FumihaHub shell as a page module. Data comes from
 * GET /api/trip_count/data (segments + server-derived stats); year-grid
 * cells render the server-derived away hours (payload.hours) as opacity
 * tiers; month-view 24h stripes are derived locally from the same
 * segment list.
 * Mutations (click a day cell) POST /api/trip_count/mark_day|undo_day and
 * re-render from the response payload — the server stays the single
 * judge (open-trip / future-day refusals come back as error keys).
 *
 * R1 lesson: this._payload is the single data source; every response
 * replaces it wholesale and triggers a full re-render, so no render path
 * can keep a stale copy alive.
 *
 * No hub tokens.css link (Stockroom/WHA shape), so :host{display:block}
 * is declared here per the hub registry display contract.
 */

const API_DATA = "/api/trip_count/data";
const API_MARK = "/api/trip_count/mark_day";
const API_UNDO = "/api/trip_count/undo_day";
const POLL_MS = 30000;

// Server error keys (strings.json exceptions section) → zh messages.
const ERROR_TEXT = {
  mark_day_future: "不能补录未来的日期。",
  undo_day_future: "不能撤销未来的日期。",
  undo_day_in_open_trip: "该日期在正在进行的出差段内，请先按「回家」闭段再撤销。",
};

const MONTH_NAMES = [
  "1月", "2月", "3月", "4月", "5月", "6月",
  "7月", "8月", "9月", "10月", "11月", "12月",
];
const DOW_NAMES = ["日", "一", "二", "三", "四", "五", "六"];

const STYLE = `
  :host { display: block; height: 100%; overflow-y: auto; }
  .wrap {
    font: 14px/1.6 var(--paper-font-body1_-_font-family, sans-serif);
    color: var(--primary-text-color, #212121);
    padding: 16px;
    max-width: 860px;
    margin: 0 auto;
    box-sizing: border-box;
  }
  .head { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
  .head h1 { font-size: 20px; margin: 0; font-weight: 600; }
  .badge {
    font-size: 12px; padding: 2px 10px; border-radius: 10px;
    background: var(--primary-color, #03a9f4); color: #fff;
  }
  .badge.off { background: var(--disabled-text-color, #9e9e9e); }
  .badge.clean {
    background: var(--success-color, #43a047);
  }
  .stats { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 16px; }
  .stat {
    background: var(--card-background-color, #fff);
    border-radius: 12px; padding: 10px 18px; min-width: 110px;
    box-shadow: var(--shadow-2dp, 0 2px 2px rgba(0,0,0,.14));
  }
  .stat .num { font-size: 26px; font-weight: 600; font-variant-numeric: tabular-nums; }
  .stat .num small { font-size: 13px; font-weight: 400; }
  .stat .lbl { font-size: 12px; color: var(--secondary-text-color, #727272); }
  .card {
    background: var(--card-background-color, #fff);
    border-radius: 12px;
    padding: 16px 20px;
    margin-bottom: 16px;
    box-shadow: var(--shadow-2dp, 0 2px 2px rgba(0,0,0,.14));
  }
  .yearnav { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
  .yearnav button {
    border: none; background: var(--secondary-background-color, #e5e5e5);
    color: var(--primary-text-color, #212121);
    border-radius: 8px; font-size: 16px; padding: 2px 12px; cursor: pointer;
  }
  .yearnav .yr { font-size: 18px; font-weight: 600; font-variant-numeric: tabular-nums; }
  .yearnav button:disabled { opacity: 0.4; cursor: default; }
  .yearnav .hint { font-size: 12px; color: var(--secondary-text-color, #727272); }
  .yeargrid { display: flex; gap: 3px; }
  .monthcol { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
  .monthcol .mhead {
    font-size: 11px; text-align: center; color: var(--secondary-text-color, #727272);
    cursor: pointer; padding: 1px 0; border-radius: 4px;
  }
  .monthcol .mhead:hover { background: var(--secondary-background-color, #e5e5e5); }
  .monthcol.selected .mhead { color: var(--primary-color, #03a9f4); font-weight: 600; }
  .daycell {
    height: 12px; border-radius: 2px; background: var(--divider-color, #e0e0e0);
    opacity: 0.45; cursor: default;
  }
  .daycell.past { opacity: 1; cursor: pointer; }
  .daycell.past:hover { outline: 2px solid var(--primary-color, #03a9f4); }
  .daycell.on { background: var(--primary-color, #03a9f4); }
  /* Away-hours heat tiers (two-layer model). The three-class selector
     outranks .past/.daycell so the tier opacity always wins. */
  .daycell.on.lvl1 { opacity: 0.35; }
  .daycell.on.lvl2 { opacity: 0.55; }
  .daycell.on.lvl3 { opacity: 0.78; }
  .daycell.on.lvl4 { opacity: 1; }
  .daycell.today { outline: 2px solid var(--accent-color, #ff9800); }
  .legend {
    display: flex; gap: 14px; margin-top: 10px; font-size: 12px;
    color: var(--secondary-text-color, #727272); align-items: center; flex-wrap: wrap;
  }
  .legend .sw { display: inline-block; width: 11px; height: 11px; border-radius: 3px; margin-right: 4px; vertical-align: -1px; }
  .monthview .mvhead { font-size: 15px; font-weight: 600; margin-bottom: 8px; }
  .dayrow { display: flex; align-items: center; gap: 8px; padding: 2px 0; }
  .dayrow .dlabel {
    width: 92px; flex: none; font-size: 12px;
    color: var(--secondary-text-color, #727272); font-variant-numeric: tabular-nums;
  }
  .dayrow .dlabel .on-day { color: var(--primary-text-color, #212121); font-weight: 600; }
  .hours { display: flex; gap: 2px; flex: 1; }
  .hourcell {
    flex: 1; height: 14px; border-radius: 2px;
    background: var(--divider-color, #e0e0e0); opacity: 0.45;
  }
  .hourcell.now { opacity: 1; }
  .hourcell.on { background: var(--primary-color, #03a9f4); opacity: 1; }
  .houraxis { display: flex; gap: 2px; margin-left: 100px; margin-top: 2px; }
  .houraxis span { flex: 1; text-align: center; font-size: 10px; color: var(--secondary-text-color, #727272); }
  .toast {
    position: sticky; bottom: 8px; margin-top: 8px; padding: 8px 14px;
    border-radius: 8px; font-size: 13px; color: #fff;
    background: var(--error-color, #db4437); display: inline-block;
  }
  .toast.ok { background: var(--success-color, #43a047); }
  .err { color: var(--error-color, #db4437); white-space: pre-wrap; }
  .hint { font-size: 12px; color: var(--secondary-text-color, #727272); }
`;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function fmtDate(d) {
  return `${d.getMonth() + 1}月${d.getDate()}日 周${DOW_NAMES[d.getDay()]}`;
}

function isoOf(d) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// Away-hours opacity tier; thresholds in hours (heat shading).
function hourLevel(hours) {
  if (hours >= 12) return "lvl4";
  if (hours >= 8) return "lvl3";
  if (hours >= 4) return "lvl2";
  return "lvl1";
}

class TripCountPage extends HTMLElement {
  constructor() {
    super();
    this._hass = null;
    this._payload = null; // single data source (R1)
    this._timer = null;
    this._pollSeq = 0; // GET generation (invalidated by settled mutations)
    this._mutSeq = 0; // POST generation (orders rapid clicks)
    this._viewYear = null; // selected year in the year nav
    this._viewMonth = null; // selected month index for the month view
    this._toast = null; // {text, ok}
    this._root = this.attachShadow({ mode: "open" });
  }

  set hass(value) {
    const first = this._hass === null;
    this._hass = value;
    // The shell injects hass after mount; react immediately so the first
    // fetch does not wait out the poll interval (Stockroom lesson).
    if (first && this.isConnected) this._refresh();
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    this._render();
    if (this._hass) this._refresh();
    this._timer = setInterval(() => this._refresh(), POLL_MS);
  }

  disconnectedCallback() {
    // Kill in-flight fetches: a stale response must not render into a
    // detached DOM after the hub unmounted this page.
    this._pollSeq += 1;
    this._mutSeq += 1;
    if (this._timer) {
      clearInterval(this._timer);
      this._timer = null;
    }
  }

  _parseSegments() {
    // shortcut: hour stripes and day cells are rendered in the browser's
    // local timezone; a browser whose zone differs from the HA zone can
    // see cells shifted by a day. Upgrade when a multi-zone user exists.
    const segs = [];
    for (const trip of this._payload?.trips || []) {
      const start = new Date(trip.start);
      const end = trip.end ? new Date(trip.end) : null;
      if (isNaN(start.getTime())) continue;
      segs.push({ start, end });
    }
    return segs;
  }

  _hourCovered(segs, day, hour, now) {
    const hStart = new Date(day.getFullYear(), day.getMonth(), day.getDate(), hour, 0, 0, 0);
    const hEnd = new Date(hStart.getTime() + 3600 * 1000);
    const nowMs = now.getTime();
    for (const seg of segs) {
      const s = seg.start.getTime();
      const e = seg.end ? seg.end.getTime() : nowMs;
      if (s < hEnd && e > hStart) return true;
    }
    return false;
  }

  _yearsAvailable(now) {
    // Union of business years AND away-hours years (F-584): a year with
    // only same-day outings has hours but no judge points — it must stay
    // reachable in the nav, and undoing a year's last business day must
    // not yank the view back to the current year.
    const years = new Set(
      [
        ...Object.keys(this._payload?.years || {}),
        ...Object.keys(this._payload?.years_hours || {}),
      ].map(Number),
    );
    years.add(now.getFullYear());
    return [...years].sort((a, b) => a - b);
  }

  async _fetch() {
    if (!this._hass) throw new Error("hass 未就绪");
    const response = await this._hass.fetchWithAuth(API_DATA);
    const payload = await response.json().catch(() => null);
    if (!response.ok || !payload || !payload.ok) {
      throw new Error(payload && payload.error ? payload.error : `HTTP ${response.status}`);
    }
    return payload;
  }

  async _refresh() {
    const seq = ++this._pollSeq;
    try {
      const payload = await this._fetch();
      if (seq !== this._pollSeq) return;
      this._payload = payload;
      this._toast = null; // a successful poll clears a stale error banner (R1 #4)
      this._render();
    } catch (err) {
      if (seq !== this._pollSeq) return;
      const wrap = this._root.querySelector(".wrap");
      if (wrap && !this._payload) {
        wrap.replaceChildren(
          el("div", "err", "面板加载失败：" + (err && err.message ? err.message : err))
        );
      } else if (this._payload) {
        this._toast = { text: "刷新失败：" + (err && err.message ? err.message : err), ok: false };
        this._render();
      }
    }
  }

  async _mutate(url, day) {
    // Two generations (trip-viz-124 R3 #4): polls and mutations each
    // carry their own counter, so a mutation is superseded only by a
    // LATER mutation, never by a poll that merely issued after the click
    // — under the old shared counter a poll with the larger number
    // landing first discarded the POST response and swallowed its
    // payload AND its error toast for up to one poll period. The R1 #2
    // and R2 #4 guarantees still hold: the later click wins, and a
    // settled mutation bumps _pollSeq so polls issued while the POST was
    // in flight cannot land after it.
    const seq = ++this._mutSeq;
    const iso = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
    try {
      const response = await this._hass.fetchWithAuth(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ date: iso }),
      });
      const payload = await response.json().catch(() => null);
      if (seq !== this._mutSeq) return; // superseded by a newer mutation
      if (!response.ok || !payload || !payload.ok) {
        const key = payload && payload.error_key;
        throw new Error((key && ERROR_TEXT[key]) || (payload && payload.error) || `HTTP ${response.status}`);
      }
      this._pollSeq += 1; // invalidate polls issued while the POST ran
      this._payload = payload; // response carries the refreshed payload
      this._toast = null;
      this._render();
    } catch (err) {
      // Reachable via a fetchWithAuth rejection while a newer mutation
      // already bumped _mutSeq: a stale error must not render either.
      if (seq !== this._mutSeq) return;
      // F-570: a settled FAILED mutation must also invalidate in-flight
      // polls — without the bump their stale success responses land
      // afterwards and clear this error toast before anyone reads it.
      this._pollSeq += 1;
      this._toast = { text: (err && err.message) || String(err), ok: false };
      this._render();
    }
  }

  _toggleDay(day) {
    // Same source the grid renders from (payload.hours): a grey cell
    // offers mark_day, a shaded one undo_day — display and action can
    // never disagree (single derivation point on the server).
    const away = (this._payload.hours || {})[isoOf(day)] || 0;
    if (away > 0) {
      this._mutate(API_UNDO, day);
    } else {
      this._mutate(API_MARK, day);
    }
  }

  _shiftYear(delta) {
    const now = new Date(this._payload.now);
    const years = this._yearsAvailable(now);
    const idx = years.indexOf(this._viewYear);
    const next = Math.min(Math.max(idx + delta, 0), years.length - 1);
    this._viewYear = years[next];
    this._viewMonth = this._viewYear === now.getFullYear() ? now.getMonth() : 0;
    this._render();
  }

  _selectMonth(month) {
    this._viewMonth = month;
    this._render();
  }

  _render() {
    const style = document.createElement("style");
    style.textContent = STYLE;
    this._root.replaceChildren(style, el("div", "wrap"));
    const wrap = this._root.querySelector(".wrap");
    if (!this._payload) {
      wrap.append(el("div", "hint", "正在加载…"));
      return;
    }
    const now = new Date(this._payload.now);
    if (this._viewYear === null || !this._yearsAvailable(now).includes(this._viewYear)) {
      this._viewYear = now.getFullYear();
      this._viewMonth = now.getMonth();
    }
    wrap.append(this._renderHead(now));
    wrap.append(this._renderStats());
    wrap.append(this._renderYearGrid(now));
    wrap.append(this._renderMonthView(now));
    if (this._toast) {
      wrap.append(el("div", "toast" + (this._toast.ok ? " ok" : ""), this._toast.text));
    }
  }

  _renderHead(now) {
    const head = el("div", "head");
    head.append(el("h1", null, "出差天数统计"));
    if (this._payload.open_trip) {
      // open_trip is ALL-segment semantics (away from home), so the
      // badge never claims a business trip for a grocery run.
      head.append(el("span", "badge", `离家 · 第 ${this._payload.day_n} 天`));
    } else {
      head.append(el("span", "badge off", "在家"));
    }
    if (this._payload.cleanable) {
      head.append(el("span", "badge clean", "可清扫"));
    }
    return head;
  }

  _renderStats() {
    const stats = el("div", "stats");
    const year = this._viewYear;
    const months = this._payload.months[String(year)] || {};
    // F-569: the month stat follows the SELECTED month of the year nav,
    // so any year shows real data — the old current-year gate made it
    // render a hardcoded 0 for every other year.
    const monthTotal = months[this._viewMonth + 1] || 0;
    const items = [
      // Away-hours group (ALL segments) — the two-layer split.
      [
        `${year} 年离家小时`,
        ((this._payload.years_hours || {})[year] || 0) + " <small>h</small>",
      ],
      // Business-trip group (decision-point segments only).
      [`${year} 年出差天数`, (this._payload.years[year] || 0) + " <small>天</small>"],
      [`${year} 年出差次数`, (this._payload.trips_per_year[year] || 0) + " <small>次</small>"],
      ["最长单次", (this._payload.longest ? this._payload.longest.days : 0) + " <small>天</small>"],
      [`${this._viewMonth + 1} 月出差天数`, monthTotal + " <small>天</small>"],
    ];
    for (const [label, value] of items) {
      const stat = el("div", "stat");
      const num = el("div", "num");
      num.innerHTML = value;
      stat.append(num, el("div", "lbl", label));
      stats.append(stat);
    }
    return stats;
  }

  _renderYearGrid(now) {
    const card = el("div", "card");
    const hoursMap = this._payload.hours || {};
    const years = this._yearsAvailable(now);
    const nav = el("div", "yearnav");
    const prev = el("button", null, "‹");
    prev.addEventListener("click", () => this._shiftYear(-1));
    const next = el("button", null, "›");
    next.addEventListener("click", () => this._shiftYear(1));
    nav.append(prev, el("span", "yr", String(this._viewYear)), next);
    nav.append(el("span", "hint", "点日期格补录/撤销；点月份看逐日 24 小时"));
    if (years.indexOf(this._viewYear) === 0) prev.disabled = true;
    if (years.indexOf(this._viewYear) === years.length - 1) next.disabled = true;
    card.append(nav);

    const grid = el("div", "yeargrid");
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    for (let m = 0; m < 12; m++) {
      const col = el("div", "monthcol" + (this._viewMonth === m ? " selected" : ""));
      const mhead = el("div", "mhead", MONTH_NAMES[m]);
      mhead.addEventListener("click", () => this._selectMonth(m));
      col.append(mhead);
      for (let d = 1; d <= 31; d++) {
        const day = new Date(this._viewYear, m, d);
        if (day.getMonth() !== m) {
          // Placeholder keeps all columns equally tall for months < 31 days.
          const pad = el("div", "daycell");
          pad.style.visibility = "hidden";
          col.append(pad);
          continue;
        }
        const cell = el("div", "daycell");
        const away = hoursMap[isoOf(day)] || 0;
        if (away > 0) {
          cell.classList.add("on");
          cell.classList.add(hourLevel(away));
        }
        if (day.getTime() === today.getTime()) cell.classList.add("today");
        if (day <= today) {
          cell.classList.add("past");
          cell.title =
            fmtDate(day) +
            (away ? ` · 离家 ${away} 小时（点击撤销）` : " · 补录为离家天");
          cell.addEventListener("click", () => this._toggleDay(day));
        }
        col.append(cell);
      }
      grid.append(col);
    }
    card.append(grid);

    const legend = el("div", "legend");
    legend.append(el("span", null, "离家小时"));
    for (const opacity of [0.35, 0.55, 0.78, 1]) {
      const sw = el("span", "sw");
      sw.style.background = "var(--primary-color, #03a9f4)";
      sw.style.opacity = String(opacity);
      legend.append(sw);
    }
    legend.append(el("span", null, "少 → 多"));
    const todayLegend = el("span");
    todayLegend.append(el("span", "sw"));
    todayLegend.firstChild.style.outline = "2px solid var(--accent-color, #ff9800)";
    todayLegend.append("今天");
    legend.append(todayLegend);
    card.append(legend);
    return card;
  }

  _renderMonthView(now) {
    const card = el("div", "card monthview");
    const segs = this._parseSegments();
    const year = this._viewYear;
    const month = this._viewMonth;
    card.append(el("div", "mvhead", `${year} 年 ${MONTH_NAMES[month]} · 逐日 24 小时`));
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const nowHour = now.getHours();
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    for (let d = 1; d <= daysInMonth; d++) {
      const day = new Date(year, month, d);
      const row = el("div", "dayrow");
      const label = el("div", "dlabel");
      label.append(`${String(d).padStart(2, "0")} 周${DOW_NAMES[day.getDay()]}`);
      const away = (this._payload.hours || {})[isoOf(day)] || 0;
      if (away > 0) label.append(el("span", "on-day", ` 离家 ${away} 小时`));
      row.append(label);
      const hours = el("div", "hours");
      const isToday = day.getTime() === today.getTime();
      const isFuture = day > today;
      for (let h = 0; h < 24; h++) {
        const cell = el("div", "hourcell");
        if (!isFuture && this._hourCovered(segs, day, h, now)) cell.classList.add("on");
        if (isToday && h === nowHour) cell.classList.add("now");
        hours.append(cell);
      }
      row.append(hours);
      card.append(row);
    }
    const axis = el("div", "houraxis");
    for (const h of [0, 4, 8, 12, 16, 20, 23]) {
      axis.append(el("span", null, String(h).padStart(2, "0")));
    }
    card.append(axis);
    return card;
  }
}

// Guard against a second module execution (e.g. the shell re-importing
// a new ?ver= URL): redefining an element throws NotSupportedError and
// the import fails, leaving the page on the stale old code (R1 #5).
if (!customElements.get("trip-count-page")) {
  customElements.define("trip-count-page", TripCountPage);
}
