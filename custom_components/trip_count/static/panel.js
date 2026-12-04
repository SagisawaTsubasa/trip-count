/**
 * Trip Count panel page — 出差天数统计面板 (trip-count-page).
 *
 * Zero-build vanilla Web Component served from static/, mounted by the
 * FumihaHub shell as a page module. Data comes from
 * GET /api/trip_count/data (segments + server-derived stats). The year
 * card is a F2 month-block calendar: 12 mini month calendars in a 4×3
 * grid — position encodes the month (no captions), weekday letters sit
 * only on the shared top row, and each 20px day cell shades the
 * server-derived away hours (payload.hours) as a continuous color-mix
 * depth (10 + 90×min(h,24)/24, opaque — no opacity tiers).
 * Clicking a month block drills into the week-band month detail below
 * the calendar (replaces the old always-on month view): rows are
 * natural weeks aligned 日→六 with a single weekday header row, one
 * 88px near-square cell per day holding a 24h vertical bar (00 top /
 * 24 bottom, inset 3px) filled by the segments' real-time proportion,
 * and the date as an in-cell knockout mask — when the segments FULLY
 * cover the top 0–3.5h band (band top ≈ the date glyph's ink bottom
 * edge) the numeral flips to the card background color and stays
 * readable on the colored bar, entirely on the fill (a segment
 * starting at 00:00 fully covers the band, so its date is knocked
 * out, never swallowed). Hover shows the bare hours count (`N 小时`).
 * Mutations (click a day cell) POST /api/trip_count/mark_day|undo_day
 * and re-render from the response payload — the server stays the single
 * judge (open-trip / future-day refusals come back as error keys).
 * A grey cell marks directly (additive, reversible); a shaded cell
 * needs a SECOND click to undo (R1-fix TC, 2026-12-04): undo_day
 * deletes/splits every segment covering that day — including non-
 * business outings — so the destructive action is damped behind an
 * arm-then-confirm step (hint toast on the first click; the armed
 * state dies with the hint toast — cleared paired at every toast
 * write: mutation success/failure, refresh success/failure, R2 [1]).
 * Mobile gets the same gate
 * (no reliance on the hover title).
 *
 * R1 lesson: this._payload is the single data source; every response
 * replaces it wholesale and triggers a full re-render, so no render path
 * can keep a stale copy alive.
 *
 * B lucian visual language (2026-12-04, 文羽面板 B 批期 1): outlined
 * cards (16px radius / 1px 14% ink border / no shadow), pill badges
 * (999px / weight 650), 26px/750 metric numerals with 12px labels, an
 * equal-division stats grid (defect ④: no lone card on phone widths)
 * and a continuous gradient legend (in-repo equivalent of the hub
 * tokens.css cx-legend-grad class). The values live inline in this
 * STYLE string — trip-count deliberately takes no tokens.css <link>,
 * keeping the panel free of cross-integration asset dependencies.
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

const DOW_NAMES = ["日", "一", "二", "三", "四", "五", "六"];

// B lucian trip-count 定稿参数（计划书 §1.3/§1.4 速查）——一处可调。
// 挖空判定 R1 修订 (2026-12-04, TRIP-BLUCIAN-131 [1])：MIN_COVER
// 0.6→1.0。带顶 3.5h ≈ 日期字形墨迹底边，故「判定带全覆盖」⇔ 彩条
// 已越过墨迹 ⇔ 白字全部落在彩条上；旧 60% 档会在 60%~满带区间翻转
// .cut，白字下半压暖灰底（对比度 ≈1.2:1，近乎不可见）。
const HEAT_BASE_PCT = 10; // 年历深浅起步 mix%（h=0 → 10%）
const HEAT_SPAN_PCT = 90; // mix% 跨度（h=24 → 100%，无极连续）
const KNOCKOUT_BAND_H = 3.5; // 挖空判定带：格顶 0–3.5h（≈字形墨迹底边）
const KNOCKOUT_MIN_COVER = 1.0; // 判定带全覆盖 → 日期切卡片底色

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
  .head h1 { font-size: 20px; margin: 0; font-weight: 650; }
  /* B lucian pill badge: 999px 圆角 + 650 字重 */
  .badge {
    font-size: 12px; padding: 2px 10px; border-radius: 999px; font-weight: 650;
    background: var(--primary-color, #03a9f4); color: #fff;
  }
  .badge.off { background: var(--disabled-text-color, #9e9e9e); }
  .badge.clean { background: var(--success-color, #43a047); }
  /* 缺陷④修复：统计卡等分网格——桌面八百宽五等分、手机 390 三等分
     （3+2，末行不再落单），替代 flex-wrap 的 2+2+1。 */
  .stats {
    display: grid; gap: 12px; margin-bottom: 16px;
    grid-template-columns: repeat(auto-fit, minmax(104px, 1fr));
  }
  /* B lucian outlined card: 16px 圆角 / 1px 14% 墨色描边 / 无阴影 */
  .stat, .card {
    background: var(--card-background-color, #fff);
    border: 1px solid color-mix(in srgb, var(--primary-text-color, #212121) 14%, transparent);
    border-radius: 16px;
  }
  .stat { padding: 10px 14px; }
  .stat .num { font-size: 26px; font-weight: 750; font-variant-numeric: tabular-nums; }
  .stat .num small { font-size: 13px; font-weight: 400; }
  .stat .lbl { font-size: 12px; color: var(--secondary-text-color, #727272); }
  .card { padding: 14px 16px; margin-bottom: 14px; }
  .yearnav { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
  .yearnav button {
    border: 1px solid color-mix(in srgb, var(--primary-text-color, #212121) 14%, transparent);
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color, #212121);
    border-radius: 8px; font-size: 16px; padding: 2px 12px; cursor: pointer;
  }
  .yearnav .yr { font-size: 18px; font-weight: 650; font-variant-numeric: tabular-nums; }
  .yearnav button:disabled { opacity: 0.4; cursor: default; }
  .yearnav .hint { font-size: 12px; color: var(--secondary-text-color, #727272); }
  /* F2 年历：4×3 迷你月历，位置即月份（无月标），星期字母只首页首行。 */
  .yeargrid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px 12px; }
  .yc-dow { grid-column: 1 / -1; display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
  .yc-dow .dowslot {
    display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px;
    text-align: center; font-size: 10px; color: var(--secondary-text-color, #727272);
  }
  .monthblock {
    display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px;
    padding: 3px; border-radius: 8px; cursor: pointer; align-content: start;
  }
  .monthblock:hover {
    background: color-mix(in srgb, var(--primary-color, #03a9f4) 7%, transparent);
  }
  .monthblock.selected { outline: 2px solid var(--primary-color, #03a9f4); }
  /* 年历格 20px 高 / 5px 圆角；空格=暖灰实色（不透明）；有数格=连续
     color-mix 深浅（inline style，JS 侧 heatMix 计算），不再分层透明度。 */
  .daycell {
    height: 20px; border-radius: 5px;
    background: color-mix(in srgb, #b3a08e 25%, var(--card-background-color, #fff));
  }
  .daycell.pad { visibility: hidden; }
  .daycell.past { cursor: pointer; }
  .daycell.past:hover { outline: 2px solid var(--primary-color, #03a9f4); }
  .daycell.today { outline: 2px solid var(--accent-color, #ff9800); }
  /* 渐变图例（cx-legend-grad 形制的仓内等效实现）。 */
  .legend {
    display: flex; align-items: center; gap: 8px; margin-top: 12px;
    font-size: 11px; color: var(--secondary-text-color, #727272);
  }
  .legend .grad {
    flex: 1; height: 8px; border-radius: 4px;
    background: linear-gradient(90deg,
      color-mix(in srgb, var(--primary-color, #03a9f4) 10%, var(--card-background-color, #fff)),
      var(--primary-color, #03a9f4));
  }
  .legend .sw { display: inline-block; width: 11px; height: 11px; border-radius: 3px; flex: none; }
  .legend .sw.today { background: transparent; border: 2px solid var(--accent-color, #ff9800); }
  .monthview .mvhead { font-size: 15px; font-weight: 650; margin-bottom: 8px; }
  /* 月详情周带：行=自然周（列对齐日→六），星期表头仅顶部一行，无侧轴。 */
  .mvgrid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 4px; }
  .mvgrid .dow {
    text-align: center; font-size: 10px; padding-bottom: 2px;
    color: var(--secondary-text-color, #727272);
  }
  .bandcell { position: relative; height: 88px; border-radius: 7px; background: var(--card-background-color, #fff); }
  .bandcell.pad { visibility: hidden; }
  /* 24h 竖条：inset 3px / radius 3px，00 上 24 下，段按真实时间比例填。 */
  .bandtrack {
    position: absolute; inset: 3px; border-radius: 3px; overflow: hidden;
    background: color-mix(in srgb, #b3a08e 25%, var(--card-background-color, #fff));
  }
  .bandfill { position: absolute; left: 0; right: 0; background: var(--primary-color, #03a9f4); }
  /* 日期=格内挖空遮罩：判定带全覆盖 → 字切卡片底色（挖空），否则墨
     色；0 点起段满带覆盖 → 挖空白字仍可读（不吞日期）。全覆盖判据
     保证白字只落在彩条已越过字形墨迹底边的格子（R1 修订）。 */
  .bdate {
    position: absolute; top: 3px; left: 7px;
    font-size: 12px; font-weight: 700; line-height: 1.2;
    font-variant-numeric: tabular-nums;
    color: var(--primary-text-color, #212121);
  }
  .bdate.cut { color: var(--card-background-color, #fff); }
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

// Away-hours depth as a continuous color-mix percentage: mix% =
// HEAT_BASE_PCT + HEAT_SPAN_PCT×min(h,24)/24, rounded to 0.1% (finer
// steps are invisible at 20px cells). Replaces the old opacity tiers.
function heatMix(hours) {
  const h = Math.min(Math.max(hours, 0), 24);
  return Math.round((HEAT_BASE_PCT + (HEAT_SPAN_PCT * h) / 24) * 10) / 10;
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
    this._viewMonth = null; // expanded drill-down month; null = collapsed
    this._toast = null; // {text, ok}
    this._armedUndo = null; // iso of the shaded cell awaiting undo confirm (TC)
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
    // shortcut: bad-segment warns are diagnostic-only — no user-visible
    // inconsistency mark. Upgrade when a real calendar/detail mismatch
    // case shows up in the wild (server-side normalize_trips keeps the
    // trigger rate near zero).
    const segs = [];
    for (const trip of this._payload?.trips || []) {
      const start = new Date(trip.start);
      const end = trip.end ? new Date(trip.end) : null;
      if (isNaN(start.getTime())) {
        console.warn("trip_count: 段起点无法解析，已忽略:", trip.start, trip.end ?? "(开放段)");
        continue;
      }
      if (end && isNaN(end.getTime())) {
        // Keep the segment with its unparsed end: null means OPEN in the
        // slice math, so corrupting it into null would paint a bar from
        // the segment tail to "now" — worse than the zero-slice silence.
        console.warn("trip_count: 段终点无法解析，该段不渲染竖条:", trip.start, trip.end);
      }
      segs.push({ start, end });
    }
    return segs;
  }

  // Per-day segment slices as day fractions {top, height} for the
  // week-band bars (real-time proportion; open segments end at "now").
  _daySlices(segs, day, now) {
    const DAY_MS = 24 * 3600 * 1000;
    const dayStart = new Date(
      day.getFullYear(),
      day.getMonth(),
      day.getDate()
    ).getTime();
    const dayEnd = dayStart + DAY_MS;
    const nowMs = now.getTime();
    const slices = [];
    for (const seg of segs) {
      const s = Math.max(seg.start.getTime(), dayStart);
      const e = Math.min(seg.end ? seg.end.getTime() : nowMs, dayEnd);
      if (e > s) {
        slices.push({ top: (s - dayStart) / DAY_MS, height: (e - s) / DAY_MS });
      }
    }
    return slices;
  }

  // Knockout verdict: do the day's slices FULLY cover the top 0–3.5h
  // band that the date label occupies (KNOCKOUT_MIN_COVER = 1.0)? The
  // band top sits at the numeral's ink bottom edge, so full coverage
  // puts the knocked-out white numeral entirely on the colored bar; a
  // segment starting at 00:00 fully covers the band
  // （「0 点起段不吞日期」由该规则自然成立）. R1 修订 (2026-12-04): the
  // old ≥60% threshold lit .cut inside the 60%–full window, where the
  // numeral's lower half rested on the warm-gray track (≈1.2:1).
  _bandCovered(slices) {
    const band = KNOCKOUT_BAND_H / 24;
    let cover = 0;
    for (const slice of slices) {
      const lo = Math.max(slice.top, 0);
      const hi = Math.min(slice.top + slice.height, band);
      if (hi > lo) cover += hi - lo;
    }
    return cover >= band * KNOCKOUT_MIN_COVER;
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
      this._armedUndo = null; // and disarms a pending undo confirm (paired with the toast)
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
        this._armedUndo = null; // the hint died with the failed poll — disarm with it (R2 [1])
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
      this._armedUndo = null; // paired: the hint dies with it (R2 [1])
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
      this._armedUndo = null; // paired with the error toast (R2 [1])
      this._render();
    }
  }

  _toggleDay(day) {
    // Same source the grid renders from (payload.hours): a grey cell
    // offers mark_day directly (additive — a backfill is reversible via
    // undo), a shaded one undo_day behind a double-click confirm. The
    // hours>0 shading is ALL-segment semantics while undo_day operates
    // on the segment ledger, so the confirmation is what keeps a stray
    // click (e.g. on touch, where the hover title never shows) from
    // deleting real non-business records (R1-fix TC); mark stays
    // single-click (asymmetric gate: additive vs destructive).
    const away = (this._payload.hours || {})[isoOf(day)] || 0;
    if (away > 0) {
      const iso = isoOf(day);
      if (this._armedUndo !== iso) {
        // First click arms only. Lifecycle: set/consume here, cleared
        // paired with the hint toast at EVERY toast write — mutation
        // success/failure, refresh success/failure (R2 [1]). No timer:
        // on the success paths the window is one poll period at most;
        // on a failing poll the window is closed by the next successful
        // refresh.
        this._armedUndo = iso;
        this._toast = { text: "再点一次确认撤销该天的离家记录", ok: true };
        this._render();
        return;
      }
      this._armedUndo = null;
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
    this._viewMonth = null; // year switch collapses the drill-down
    this._render();
  }

  // Toggle the month drill-down (null = collapsed year-only view). While
  // collapsed, the month stat anchors to the payload-now month — always
  // real data of _viewYear (F-569 semantics kept).
  _selectMonth(month) {
    this._viewMonth = this._viewMonth === month ? null : month;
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
      this._viewMonth = null; // the year vanished -> collapse the drill-down too (R1-fix TD-3)
    }
    wrap.append(this._renderHead(now));
    wrap.append(this._renderStats(now));
    wrap.append(this._renderYearGrid(now));
    if (this._viewMonth !== null) {
      wrap.append(this._renderMonthView(now));
    }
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

  _renderStats(now) {
    const stats = el("div", "stats");
    const year = this._viewYear;
    const months = this._payload.months[String(year)] || {};
    // F-569: the month stat follows the expanded drill-down month; while
    // collapsed it anchors to the payload-now month, so any year shows
    // real data — the old current-year gate made it render a hardcoded 0
    // for every other year.
    const anchorMonth = this._viewMonth === null ? now.getMonth() : this._viewMonth;
    const monthTotal = months[anchorMonth + 1] || 0;
    const items = [
      // Away-hours group (ALL segments) — the two-layer split.
      [
        `${year} 年离家小时`,
        ((this._payload.years_hours || {})[year] || 0) + " <small>h</small>",
      ],
      // Business-trip group (decision-point segments only).
      [`${year} 年出差天数`, (this._payload.years[year] || 0) + " <small>天</small>"],
      [`${year} 年出差次数`, (this._payload.trips_per_year[year] || 0) + " <small>次</small>"],
      ["累计最长单次", (this._payload.longest ? this._payload.longest.days : 0) + " <small>天</small>"],
      [`${year} 年 ${anchorMonth + 1} 月出差天数`, monthTotal + " <small>天</small>"],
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
    nav.append(
      el("span", "hint", "点月块展开逐日 24 小时；点日期格补录；已着色格再点一次确认撤销"),
    );
    if (years.indexOf(this._viewYear) === 0) prev.disabled = true;
    if (years.indexOf(this._viewYear) === years.length - 1) next.disabled = true;
    card.append(nav);

    // F2 month-block calendar: 12 mini month calendars in a 4×3 grid;
    // position = month (no captions), weekday letters only on the
    // shared top row (same 4×7 layout as the blocks, so columns align).
    const dowRow = el("div", "yc-dow");
    for (let slot = 0; slot < 4; slot++) {
      const letters = el("div", "dowslot");
      for (const name of DOW_NAMES) letters.append(el("span", null, name));
      dowRow.append(letters);
    }
    const grid = el("div", "yeargrid");
    grid.append(dowRow);
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    for (let m = 0; m < 12; m++) {
      const block = el(
        "div",
        "monthblock" + (this._viewMonth === m ? " selected" : ""),
      );
      // Block click selects/toggles the drill-down. A click bubbling
      // from a day cell only OPENS the month — toggling there would
      // close it mid-mutation; clicking a day in the open month keeps
      // it open (the toggle stays on the block's own surface).
      block.addEventListener("click", (ev) => {
        const hitDay = !!(ev.target && ev.target.closest(".daycell"));
        if (this._viewMonth !== m || !hitDay) this._selectMonth(m);
      });
      const firstDow = new Date(this._viewYear, m, 1).getDay();
      const daysInMonth = new Date(this._viewYear, m + 1, 0).getDate();
      for (let i = 0; i < firstDow; i++) {
        block.append(el("div", "daycell pad"));
      }
      for (let d = 1; d <= daysInMonth; d++) {
        const day = new Date(this._viewYear, m, d);
        const cell = el("div", "daycell");
        const away = hoursMap[isoOf(day)] || 0;
        if (away > 0) {
          cell.classList.add("on");
          cell.style.background = `color-mix(in srgb, var(--primary-color, #03a9f4) ${heatMix(away)}%, var(--card-background-color, #fff))`;
        }
        if (day.getTime() === today.getTime()) cell.classList.add("today");
        if (day <= today) {
          cell.classList.add("past");
          cell.title =
            fmtDate(day) +
            (away ? ` · 离家 ${away} 小时（再点一次确认撤销）` : " · 补录为离家天");
          cell.addEventListener("click", () => this._toggleDay(day));
        }
        block.append(cell);
      }
      grid.append(block);
    }
    card.append(grid);

    const legend = el("div", "legend");
    legend.append(el("span", null, "离家小时"));
    legend.append(el("span", "grad"));
    legend.append(el("span", null, "少 → 多"));
    legend.append(el("span", "sw today"));
    legend.append(el("span", null, "今天"));
    card.append(legend);
    return card;
  }

  _renderMonthView(now) {
    const card = el("div", "card monthview");
    const segs = this._parseSegments();
    const year = this._viewYear;
    const month = this._viewMonth;
    card.append(el("div", "mvhead", `${year} 年 ${month + 1} 月 · 每格 24 小时`));
    const hoursMap = this._payload.hours || {};
    // Week-band grid: rows are natural weeks (columns 日→六), the
    // weekday header is the detail's single top row, no side axis.
    const grid = el("div", "mvgrid");
    for (const name of DOW_NAMES) grid.append(el("span", "dow", name));
    const firstDow = new Date(year, month, 1).getDay();
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    for (let i = 0; i < firstDow; i++) {
      grid.append(el("div", "bandcell pad"));
    }
    for (let d = 1; d <= daysInMonth; d++) {
      const day = new Date(year, month, d);
      const away = hoursMap[isoOf(day)] || 0;
      const slices = this._daySlices(segs, day, now);
      const box = el("div", "bandcell");
      const track = el("div", "bandtrack");
      for (const slice of slices) {
        const fill = el("div", "bandfill");
        fill.style.top = `${Math.round(slice.top * 10000) / 100}%`;
        fill.style.height = `${Math.round(slice.height * 10000) / 100}%`;
        track.append(fill);
      }
      box.append(track);
      const label = el("div", "bdate", String(d));
      if (this._bandCovered(slices)) label.classList.add("cut");
      box.append(label);
      // Hover hint: the bare hours count, no 「离家」 wording (决策 4).
      box.title = `${away} 小时`;
      grid.append(box);
    }
    card.append(grid);
    return card;
  }
}

// Guard against a second module execution (e.g. the shell re-importing
// a new ?ver= URL): redefining an element throws NotSupportedError and
// the import fails, leaving the page on the stale old code (R1 #5).
if (!customElements.get("trip-count-page")) {
  customElements.define("trip-count-page", TripCountPage);
}
