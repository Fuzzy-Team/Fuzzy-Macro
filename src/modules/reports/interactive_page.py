"""The interactive report page, served by the stream server at /report."""

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#1b1715">
<title>Fuzzy Macro Report</title>
<style>
:root {
  --bg: #1b1715; --panel: #392c26; --outline: #48372f; --graph: #261e19; --grid: #50403b;
  --text: #dfdcda; --dim: #a69a92; --accent: #ab8062; --honey: #f4ba1b;
  --gather: #a8f678; --convert: #fac541; --other: #8f969e;
  color-scheme: dark;
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  padding: 16px max(16px, env(safe-area-inset-right, 0px)) 32px max(16px, env(safe-area-inset-left, 0px));
  -webkit-tap-highlight-color: transparent;
}
body.dragging { user-select: none; -webkit-user-select: none; cursor: ew-resize; }
h1, h2 { margin: 0; text-wrap: balance; }
h1 { font-size: 1.25rem; }
h2 { font-size: .8rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--dim); }
button { font: inherit; color: inherit; touch-action: manipulation; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.wrap { max-width: 1400px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }

.bar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 16px; }
.bar .grow { flex: 1 1 12rem; min-width: 0; }
.tabs, .tools, .seg { display: flex; gap: 4px; padding: 3px; background: var(--panel); border: 1px solid var(--outline); border-radius: 10px; }
.tabs button, .tools button, .seg button, .chip, .link {
  border: 0; background: transparent; border-radius: 7px; padding: 6px 14px; cursor: pointer; color: var(--dim);
  transition: background-color .15s, color .15s;
}
.tabs button:hover, .tools button:hover, .seg button:hover, .link:hover { background: var(--outline); color: var(--text); }
.tabs button[aria-selected="true"], .seg button[aria-pressed="true"] { background: var(--accent); color: var(--bg); font-weight: 600; }
.tools button { padding: 6px 11px; }
.tools button[hidden] { display: none; }
.status { color: var(--dim); font-size: .85rem; display: flex; align-items: center; gap: 8px; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: var(--dim); flex: none; }
.dot.live { background: var(--gather); }
.dot.err { background: #e5625a; }

.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
.tile, .panel { background: var(--panel); border: 1px solid var(--outline); border-radius: 12px; padding: 14px 16px; min-width: 0; }
.tile .big { font-size: 1.75rem; font-weight: 700; font-variant-numeric: tabular-nums; line-height: 1.2; overflow-wrap: anywhere; }
.tile .sub { color: var(--dim); font-size: .85rem; font-variant-numeric: tabular-nums; }
.up { color: var(--gather); } .down { color: #e5625a; }

.layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; align-items: start; }
@media (min-width: 980px) { .layout { grid-template-columns: minmax(0, 1fr) 300px; } }
.col { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.panel header { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px 12px; margin-bottom: 10px; }
.panel header .note { color: var(--dim); font-size: .8rem; }
canvas { display: block; width: 100%; background: var(--graph); border-radius: 8px; touch-action: pan-y; cursor: crosshair; }
canvas.big { height: 230px; }
canvas.bp { height: 150px; }
canvas.mini { height: 70px; }

.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; align-items: center; }
.chip { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border: 1px solid var(--outline); background: var(--graph); }
.chip[aria-pressed="true"] { color: var(--text); border-color: var(--accent); }
.chip[aria-pressed="false"] { opacity: .55; }
.chip:hover { background: var(--outline); }
.chip img, .bhead img { width: 18px; height: 18px; object-fit: contain; }
.link { padding: 4px 8px; font-size: .85rem; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 10px; }
.card { background: var(--graph); border: 1px solid var(--outline); border-radius: 10px; padding: 8px; min-width: 0; }
.card[hidden] { display: none; }
.card canvas { background: transparent; height: 64px; }
.bhead { display: flex; align-items: center; gap: 8px; min-width: 0; margin-bottom: 4px; }
.bname { font-weight: 600; flex: 1 1 0; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bval { color: var(--accent); font-variant-numeric: tabular-nums; white-space: nowrap; }
.bsub { color: var(--dim); font-size: .78rem; font-variant-numeric: tabular-nums; }

.donutwrap { display: flex; align-items: center; gap: 16px; }
.donutwrap canvas { width: 130px; height: 130px; flex: none; background: transparent; cursor: default; touch-action: auto; }
.legend { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; min-width: 0; flex: 1 1 0; }
.legend li { display: flex; align-items: flex-start; gap: 8px; font-variant-numeric: tabular-nums; }
.legend i { width: 10px; height: 10px; border-radius: 3px; flex: none; margin-top: 5px; }
.legend .d { color: var(--dim); font-size: .85rem; }
.counts { display: grid; grid-template-columns: 1fr auto; gap: 8px 12px; margin: 0; }
.counts dt { color: var(--dim); } .counts dd { margin: 0; font-weight: 700; font-variant-numeric: tabular-nums; text-align: right; }

.tablewrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
th, td { padding: 8px 10px; text-align: right; white-space: nowrap; border-bottom: 1px solid var(--outline); }
th:nth-child(-n+2), td:nth-child(-n+2) { text-align: left; }
thead th { font-weight: 600; color: var(--dim); padding: 0; }
thead th button { width: 100%; border: 0; background: transparent; padding: 8px 10px; cursor: pointer; text-align: inherit; color: inherit; border-radius: 6px; }
thead th button:hover { color: var(--text); background: var(--outline); }
tbody th { font-weight: 500; text-align: left; }
tr.live th, tr.live td { background: rgba(255, 255, 255, .03); }
.sw { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 8px; background: var(--outline); }
.tag { font-size: .7rem; text-transform: uppercase; letter-spacing: .06em; color: var(--gather); margin-left: 6px; }
input[type="checkbox"] { width: 18px; height: 18px; accent-color: var(--accent); cursor: pointer; }
select { background: var(--graph); color: var(--text); border: 1px solid var(--outline); border-radius: 7px; padding: 5px 8px; font: inherit; }
.lg { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 0 0 12px; padding: 0; list-style: none; font-variant-numeric: tabular-nums; }
#tip {
  position: fixed; z-index: 10; pointer-events: none; min-width: 190px; max-width: 280px;
  background: var(--bg); border: 1px solid var(--accent); border-radius: 10px; padding: 8px 10px;
  box-shadow: 0 8px 24px rgba(0,0,0,.45); font-size: .82rem; font-variant-numeric: tabular-nums;
}
#tip[hidden] { display: none; }
#tip .t { font-weight: 700; margin-bottom: 4px; }
#tip .r { display: flex; justify-content: space-between; gap: 12px; }
#tip .r span:first-child { color: var(--dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
#tip .c { margin-top: 4px; }
#tip .c .n { color: var(--dim); }
#tip .c .v { padding-left: 16px; }
.empty { text-align: center; color: var(--dim); padding: 32px 16px; }
[hidden] { display: none !important; }
.pick { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pick select { flex: 1 1 220px; min-width: 0; max-width: 460px; }
.pick button { border: 1px solid var(--outline); background: var(--panel); border-radius: 7px; padding: 5px 11px; cursor: pointer; color: var(--text); }
.pick button:hover:not(:disabled) { background: var(--outline); }
.pick button:disabled { opacity: .4; cursor: default; }
.pick .note { color: var(--dim); font-size: .85rem; }
.row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 16px; color: var(--dim); }
.row label { display: flex; align-items: center; gap: 8px; }
.seg.modes { align-self: flex-start; }
.sidegrid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
@media (min-width: 900px) { .sidegrid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.sidepane { display: flex; flex-direction: column; gap: 8px; }
.sidepane header { margin-bottom: 0; flex-wrap: nowrap; align-items: center; }
.sidepane .sel { display: flex; align-items: center; flex: 1 1 auto; min-width: 0; }
.sidepane .sel select { flex: 1 1 auto; min-width: 0; }
.sidepane .stat { margin: 0; color: var(--dim); font-size: .85rem; font-variant-numeric: tabular-nums; }
.seg.ranges { align-self: flex-start; flex-wrap: wrap; }
[data-stat="gathering_time"] { background: #199e70; }
[data-stat="converting_time"] { background: #d95926; }
[data-stat="misc_time"] { background: #3987e5; }
[data-stat="bug_run_time"] { background: #c98500; }
#st-table th, #st-table td { text-align: right; padding: 8px 10px; }
#st-table th:first-child { text-align: left; }
.stchart { display: flex; justify-content: center; align-items: flex-end; gap: 2px; height: 230px; padding: 8px; background: var(--graph); border-radius: 8px; }
.stcol { flex: 1 1 0; min-width: 0; max-width: 96px; height: 100%; display: flex; flex-direction: column; justify-content: flex-end; gap: 0; padding: 0; border: 0; background: transparent; cursor: pointer; }
.stcol:hover, .stcol:focus-visible { background: var(--outline); }
.ststack { display: flex; flex-direction: column-reverse; gap: 1px; min-height: 0; border-radius: 3px 3px 0 0; overflow: hidden; }
.stends { display: flex; justify-content: space-between; margin-top: 6px; color: var(--dim); font-size: .8rem; }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
</style>
</head>
<body>
<div class="wrap">
  <div class="bar">
    <h1 class="grow">Fuzzy Macro Report</h1>
    <div class="tabs" role="tablist" aria-label="Report">
      <button type="button" role="tab" id="tab-hourly" data-kind="hourly" aria-selected="true">Hourly</button>
      <button type="button" role="tab" id="tab-session" data-kind="session" aria-selected="false">Session</button>
      <button type="button" role="tab" id="tab-compare" data-kind="compare" aria-selected="false">Compare</button>
      <button type="button" role="tab" id="tab-statistics" data-kind="statistics" aria-selected="false">Statistics</button>
    </div>
    <div class="tools" role="group" aria-label="Zoom" id="zoom">
      <button type="button" id="zin" aria-label="Zoom in" title="Zoom in">+</button>
      <button type="button" id="zout" aria-label="Zoom out" title="Zoom out">&minus;</button>
      <button type="button" id="zreset" hidden>Reset Zoom</button>
    </div>
    <div class="tools" role="group" aria-label="Export" id="export">
      <button type="button" id="x-csv" title="Save this report's numbers as a CSV file">Export CSV</button>
      <button type="button" id="x-json" title="Save this report's numbers as a JSON file">Export JSON</button>
    </div>
    <div class="status" role="status"><span class="dot" id="dot"></span><span id="status">Loading&hellip;</span></div>
  </div>

  <div class="pick" id="pick" hidden>
    <button type="button" id="pick-older" aria-label="Older report">&#9664;</button>
    <select id="pick-sel" aria-label="Report to view"></select>
    <button type="button" id="pick-newer" aria-label="Newer report">&#9654;</button>
    <span class="note" id="pick-note"></span>
  </div>

  <div id="empty" class="panel empty" hidden>No report data yet. Start the macro and give it a few minutes to collect samples.</div>

  <div id="main" hidden>
    <section class="tiles" aria-label="Summary" id="tiles"></section>
    <div class="layout" style="margin-top:16px">
      <div class="col">
        <section class="panel">
          <header><h2>Honey per Second</h2><span class="note">Drag across any graph to zoom &middot; arrow keys move the readout</span></header>
          <canvas class="big" id="c-honey" tabindex="0" role="img" aria-label="Honey per second over time"></canvas>
        </section>
        <section class="panel">
          <header><h2>Backpack</h2><span class="note" id="bp-note"></span></header>
          <canvas class="bp" id="c-bp" tabindex="0" role="img" aria-label="Backpack fill over time"></canvas>
        </section>
        <section class="panel">
          <header><h2>Buff Uptime</h2><span class="note">Click a buff to show or hide it</span></header>
          <div class="chips" id="chips" role="group" aria-label="Buffs"></div>
          <div class="cards" id="cards"></div>
        </section>
      </div>
      <aside class="col">
        <section class="panel">
          <header><h2>Time Split</h2><span class="note" id="split-note"></span></header>
          <div class="donutwrap"><canvas id="c-donut" role="img" aria-label="Share of time gathering, converting and other"></canvas><ul class="legend" id="legend"></ul></div>
        </section>
        <section class="panel">
          <header><h2>Activity</h2></header>
          <dl class="counts" id="counts"></dl>
        </section>
      </aside>
    </div>
  </div>

  <div id="stats" class="col" hidden>
    <div class="seg ranges" role="group" aria-label="Time range">
      <button type="button" data-range="session" aria-pressed="false">This session</button>
      <button type="button" data-range="today" aria-pressed="false">Today</button>
      <button type="button" data-range="week" aria-pressed="true">Last 7 days</button>
      <button type="button" data-range="month" aria-pressed="false">Last 30 days</button>
      <button type="button" data-range="lifetime" aria-pressed="false">Lifetime</button>
    </div>
    <div id="st-empty" class="panel empty" hidden></div>
    <div class="col" id="st-body" hidden>
    <div class="layout">
      <div class="col">
        <section class="panel" id="st-chart-panel">
          <header><h2>Time Recorded</h2><span class="note" id="st-scale"></span></header>
          <div class="stchart" id="st-chart"></div>
          <div class="stends"><span id="st-first"></span><span id="st-last"></span></div>
        </section>
      </div>
      <aside class="col">
        <section class="panel">
          <header><h2>Time</h2><span class="note" id="st-total"></span></header>
          <ul class="legend" id="st-legend"></ul>
        </section>
        <section class="panel">
          <header><h2>Activity</h2></header>
          <dl class="counts" id="st-counts"></dl>
        </section>
      </aside>
    </div>
    <section class="panel" id="st-days-panel">
      <header><h2>Daily Totals</h2></header>
      <div class="tablewrap"><table id="st-table"></table></div>
    </section>
    </div>
  </div>

  <div id="compare" hidden>
    <div class="col">
      <div class="seg modes" role="group" aria-label="Compare layout">
        <button type="button" data-mode="overlay" aria-pressed="true">Overlay</button>
        <button type="button" data-mode="side" aria-pressed="false">Side by side</button>
      </div>
      <div class="col" id="cmp-overlay">
      <section class="panel">
        <header>
          <h2>Past Reports</h2>
          <div class="seg" role="group" aria-label="Report type">
            <button type="button" id="scope-sessions" data-scope="sessions" aria-pressed="true">Sessions</button>
            <button type="button" id="scope-hours" data-scope="hours" aria-pressed="false">Hours</button>
          </div>
        </header>
        <p class="note" id="cmp-note" style="margin:0 0 10px;color:var(--dim)"></p>
        <div class="tablewrap"><table id="cmp-table"></table></div>
      </section>
      <ul class="lg" id="cmp-legend" aria-label="Selected reports"></ul>
      <section class="panel">
        <header><h2>Honey per Second</h2><span class="note">Aligned by time since the start &middot; drag to zoom</span></header>
        <canvas class="big" id="o-honey" tabindex="0" role="img" aria-label="Honey per second for the selected reports"></canvas>
      </section>
      <section class="panel">
        <header><h2>Backpack</h2></header>
        <canvas class="bp" id="o-bp" tabindex="0" role="img" aria-label="Backpack fill for the selected reports"></canvas>
      </section>
      <section class="panel">
        <header><h2>Buff Uptime</h2><label>Buff <select id="cmp-buff"></select></label></header>
        <canvas class="bp" id="o-buff" tabindex="0" role="img" aria-label="Buff uptime for the selected reports"></canvas>
      </section>
      </div>
      <div class="col" id="side" hidden>
        <div class="row">
          <label>Buff <select id="side-buff"></select></label>
          <span>Pick any hour or session in each box. Both honey graphs share one scale.</span>
        </div>
        <div class="sidegrid" id="sidegrid"></div>
      </div>
    </div>
  </div>
</div>
<div id="tip" hidden></div>
<div class="sr" id="live" aria-live="polite"></div>
<noscript>This page needs JavaScript.</noscript>

<script>
"use strict";
const $ = (s) => document.querySelector(s);
const NF = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 2 });
const fmt = (n) => NF.format(n || 0);
const pct = (n) => Math.round(n) + "%";

const kindFromHash = () => ({ "#session": "session", "#compare": "compare", "#statistics": "statistics" })[location.hash] || "hourly";
let DATA = null, kind = kindFromHash();
let zoom = null, hover = null, drag = null, fetchedAt = 0, failed = false, builtKey = "", dataVersion = 0;
const viewId = { hourly: "live", session: "live" };
// A cookie, because the report's port can change between runs and localStorage is separate for each port.
let hidden = new Set();
const saveHidden = () => { document.cookie = "fuzzyReportHidden=" + encodeURIComponent(JSON.stringify([...hidden])) + "; Path=/report; Max-Age=31536000; SameSite=Lax"; };
try {
  const saved = document.cookie.match(/(?:^|; )fuzzyReportHidden=([^;]*)/);
  hidden = new Set(JSON.parse(saved ? decodeURIComponent(saved[1]) : "[]"));
  if (hidden.size) saveHidden();  // keeps it from expiring
} catch (e) {}

function rep() {
  if (!DATA || kind === "compare" || kind === "statistics") return null;
  if (viewId[kind] !== "live") return cmp.cache[viewId[kind]] || null;
  return DATA.hasData ? DATA.reports[kind] || null : null;
}
const C = () => DATA ? DATA.theme : {};

/* ---------- time ---------- */
function fullRange(ch) {
  if (kind !== "compare") { const r = rep(); return [r.from, Math.max(r.to, r.from + 60)]; }
  const list = shown();
  if (cmp.mode !== "side") return [0, Math.max(60, ...list.map((e) => e.to))];
  const own = ch && ch.slot ? list.filter((e) => e.slot === ch.slot) : list, set = own.length ? own : list;
  if (!set.length) return [0, 60];
  const lo = Math.min(...set.map((e) => e.from));
  return [lo, Math.max(lo + 60, ...set.map((e) => e.to))];
}
const view = (ch) => zoom || fullRange(ch);
function fmtDur(s) {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  if (h) return h + "h " + m + "m";
  return m ? m + "m" + (x ? " " + x + "s" : "") : x + "s";
}
const clockFmt = {};
function clock(epoch, seconds) {
  const key = (seconds ? "s" : "m") + DATA.timeFormat;
  clockFmt[key] = clockFmt[key] || new Intl.DateTimeFormat(undefined, {
    hour: "numeric", minute: "2-digit", second: seconds ? "2-digit" : undefined,
    hourCycle: DATA.timeFormat === 12 ? "h12" : "h23",
  });
  return clockFmt[key].format(new Date(epoch * 1000));
}
function axisLabel(t, span, r) {
  return r && r.clock ? clock(r.origin + t, span < 600) : fmtDur(t);
}
function tipTime(t) {
  const r = rep();
  if (!r) return fmtDur(t) + " in";
  return r.clock ? clock(r.origin + t, true) : fmtDur(t) + " in · " + clock(r.origin + t, false);
}
function at(t0, step, arr, t) {
  const i = Math.round((t - t0) / step);
  if (i < 0 || i >= arr.length) return null;
  const v = arr[i];
  return v === null || v === undefined ? null : v;
}

/* ---------- buff helpers ---------- */
const buffAt = (row, s, t, grid) => { const b = grid || rep().buffs; return at(b.t0, b.step, s.data, t); };
function activeAt(row, idx) {
  return row.series.some((s) => (s.data[idx] || 0) > 0);
}
function buffStats(row) {
  const b = rep().buffs, [v0, v1] = view();
  let n = 0, on = 0, gn = 0, gon = 0;
  for (let i = 0; i < b.gather.length; i++) {
    const t = b.t0 + i * b.step;
    if (t < v0 || t > v1) continue;
    if (row.series[0].data[i] === null) continue;
    const act = activeAt(row, i);
    n++; if (act) on++;
    if (b.gather[i] === 1) { gn++; if (act) gon++; }
  }
  return { up: n ? on / n * 100 : 0, gup: gn ? gon / gn * 100 : null, n };
}
function buffText(row, t, grid) {
  const parts = [];
  for (const s of row.series) {
    const v = buffAt(row, s, t, grid);
    if (!v) continue;
    const label = row.binary ? "On" : "×" + v;
    parts.push(s.name ? s.name.split(" ")[0] + " " + label : label);
  }
  return parts.join(" · ");
}

/* ---------- drawing ---------- */
const charts = [];
function prep(c) {
  const dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
  const W = Math.round(w * dpr), H = Math.round(h * dpr);
  if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  return [g, w, h];
}
function area(g, pts, base, color, alpha, line) {
  if (!pts.length) return;
  g.beginPath(); g.moveTo(pts[0][0], base);
  for (const p of pts) g.lineTo(p[0], p[1]);
  g.lineTo(pts[pts.length - 1][0], base); g.closePath();
  g.fillStyle = color; g.globalAlpha = alpha; g.fill(); g.globalAlpha = 1;
  g.beginPath(); pts.forEach((p, i) => i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]));
  g.strokeStyle = color; g.lineWidth = line || 1.5; g.lineJoin = "round"; g.stroke();
}
// consecutive samples (value !== null) become separate runs of points
function runs(t0, step, arr, X, Y, stepped, v0, v1) {
  const out = []; let cur = [];
  const flush = () => { if (cur.length) out.push(cur); cur = []; };
  for (let i = 0; i < arr.length; i++) {
    const t = t0 + i * step;
    if (t < v0 - step * 2 || t > v1 + step) { flush(); continue; }
    const v = arr[i];
    if (v === null || v === undefined) { flush(); continue; }
    if (stepped) { cur.push([X(t), Y(v)], [X(t + step), Y(v)]); } else cur.push([X(t), Y(v)]);
  }
  flush();
  return out;
}
function drawChartBase(ch, r, th, ents, sideAll, w, h, dpr, W, H, v0, v1, key) {
  const base = ch.baseCanvas || (ch.baseCanvas = document.createElement("canvas"));
  if (base.width !== W || base.height !== H) { base.width = W; base.height = H; }
  const g = base.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);

  const big = ch.type !== "buff";
  const L = big ? 54 : 2, R = big ? 10 : 2, T = big ? 10 : 4, B = big ? 24 : 2;
  const pw = w - L - R, ph = h - T - B;
  const X = (t) => L + (t - v0) / (v1 - v0) * pw;
  g.font = "11px system-ui, sans-serif";
  g.fillStyle = th.dim; g.strokeStyle = th.grid; g.lineWidth = 1;

  let yMax = 1, ticks = [], sets = [];
  const honeySets = (list) => {
    for (const x of list) {
      const rate = rateOf(x.h);
      for (let i = 0; i < rate.length; i++) { const t = x.h.t0 + i * x.h.step; if (t >= v0 - x.h.step && t <= v1 + x.h.step) yMax = Math.max(yMax, rate[i]); }
      if (!x.skip) sets.push({ t0: x.h.t0, step: x.h.step, arr: rate, color: x.color, stepped: false });
    }
    yMax *= 1.1;
    ticks = [0, .25, .5, .75, 1].map((f) => [f * yMax, fmt(f * yMax)]);
  };
  if (ch.type === "honey") honeySets([{ h: r.honey, color: th.honey }]);
  else if (ch.type === "ohoney") honeySets(ch.slot ? sideAll.map((e) => ({ h: e.honey, color: e.color, skip: e.slot !== ch.slot })) : ents.map((e) => ({ h: e.honey, color: e.color })));
  else if (ch.type === "bp") {
    yMax = 100; ticks = [[0, "0%"], [50, "50%"], [100, "100%"]];
    sets = [{ t0: r.backpack.t0, step: r.backpack.step, arr: r.backpack.values, color: "grad", stepped: false }];
  } else if (ch.type === "obp") {
    yMax = 100; ticks = [[0, "0%"], [50, "50%"], [100, "100%"]];
    sets = ents.map((e) => ({ t0: e.backpack.t0, step: e.backpack.step, arr: e.backpack.values, color: e.color, stepped: false }));
  } else if (ch.type === "obuff") {
    for (const e of ents) {
      const row = e.buffs.rows.find((x) => x.key === cmp.buff);
      if (!row) continue;
      yMax = row.max;
      sets.push({ t0: e.buffs.t0, step: e.buffs.step, arr: combine(row), color: e.color, stepped: true });
    }
    ticks = [[0, "0"], [yMax / 2, "\u00d7" + yMax / 2], [yMax, "\u00d7" + yMax]];
  } else {
    yMax = ch.row.max;
    sets = ch.row.series.map((s) => ({ t0: r.buffs.t0, step: r.buffs.step, arr: s.data, color: s.color, stepped: true }));
  }
  const Y = (v) => T + ph - Math.min(1, Math.max(0, v / yMax)) * ph;
  if (big) {
    for (const [v, label] of ticks) {
      g.beginPath(); g.moveTo(L, Y(v)); g.lineTo(L + pw, Y(v)); g.globalAlpha = .6; g.stroke(); g.globalAlpha = 1;
      g.textAlign = "right"; g.textBaseline = "middle"; g.fillText(label, L - 8, Y(v));
    }
    g.textBaseline = "alphabetic";
    for (let k = 0; k < 5; k++) {
      const t = v0 + (v1 - v0) * k / 4;
      g.textAlign = k === 0 ? "left" : k === 4 ? "right" : "center";
      g.fillText(axisLabel(t, v1 - v0, ch.slot ? ents[0] : r), X(t), h - 7);
    }
  } else {
    g.beginPath(); g.moveTo(L, T + ph - .5); g.lineTo(L + pw, T + ph - .5); g.stroke();
  }
  g.save(); g.beginPath(); g.rect(L, T, pw, ph); g.clip();
  let any = false;
  for (const s of sets) {
    let color = s.color;
    if (color === "grad") {
      color = g.createLinearGradient(0, Y(0), 0, Y(100));
      color.addColorStop(0, "#41ff80"); color.addColorStop(.6, "#feca40"); color.addColorStop(1, "#ff4a3c");
    }
    for (const run of runs(s.t0, s.step, s.arr, X, Y, s.stepped, v0, v1)) {
      any = any || run.length > 1;
      area(g, run, Y(0), color, ch.type[0] === "o" && !ch.slot ? .1 : ch.type === "buff" && ch.row.series.length > 1 ? .3 : .25, big ? 2 : 1.25);
    }
  }
  g.restore();
  ch.geo = { L, R, pw, v0, v1 };
  ch.overlay = { T, ph, yMax, big, sets, any };
  ch.baseKey = key;
  ch.baseRow = ch.row;
  if (kind === "compare") ch.baseHistory = cmp.list;
}
function chartBaseKey(ch, th, w, h, dpr) {
  // Check even on hover: a history response or a zoom can land before the queued frame.
  const parts = [dataVersion, kind, viewId[kind], zoom, w, h, dpr, DATA.timeFormat, th.grid, th.dim, th.honey];
  if (kind === "compare") {
    parts.push(cmp.mode, cmp.scope, cmp.buff, ch.slot ? cmp.side : cmp.picks[cmp.scope]);
  }
  return JSON.stringify(parts);
}
function drawChart(ch) {
  const c = ch.canvas, dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
  const W = Math.round(w * dpr), H = Math.round(h * dpr);
  if (W <= 0 || H <= 0) return;
  const th = C(), key = chartBaseKey(ch, th, w, h, dpr);
  if (ch.baseKey !== key || ch.baseRow !== ch.row || (kind === "compare" && ch.baseHistory !== cmp.list)) {
    const sideAll = ch.slot ? sideEntries() : [];
    const ents = kind !== "compare" ? [] : ch.slot ? sideAll.filter((e) => e.slot === ch.slot) : pickedEntries();
    const [v0, v1] = view(ch);
    drawChartBase(ch, rep(), th, ents, sideAll, w, h, dpr, W, H, v0, v1, key);
  }
  if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
  const g = c.getContext("2d");
  // Blit the cached chart layer so hover/drag redraws never rebuild series geometry.
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.clearRect(0, 0, W, H);
  g.drawImage(ch.baseCanvas, 0, 0);
  g.setTransform(dpr, 0, 0, dpr, 0, 0);

  const geo = ch.geo, ov = ch.overlay;
  if (!geo || !ov) return;
  const { L, pw, v0, v1 } = geo;
  const { T, ph, yMax, big, sets } = ov;
  const X = (t) => L + (t - v0) / (v1 - v0) * pw;
  const Y = (v) => T + ph - Math.min(1, Math.max(0, v / yMax)) * ph;
  g.save(); g.beginPath(); g.rect(L, T, pw, ph); g.clip();
  if (drag) {
    const a = X(Math.min(drag.a, drag.b)), b = X(Math.max(drag.a, drag.b));
    g.fillStyle = th.accent; g.globalAlpha = .25; g.fillRect(a, T, b - a, ph); g.globalAlpha = 1;
  }
  if (hover !== null && hover >= v0 && hover <= v1) {
    g.strokeStyle = th.text; g.globalAlpha = .75; g.beginPath(); g.moveTo(X(hover) + .5, T); g.lineTo(X(hover) + .5, T + ph); g.stroke(); g.globalAlpha = 1;
    if (big) {
      for (const s of sets) {
        const v = at(s.t0, s.step, s.arr, hover);
        if (v === null) continue;
        g.beginPath(); g.arc(X(hover), Y(v), 4, 0, 6.3); g.fillStyle = th.text; g.fill();
      }
    }
  }
  g.restore();
  if (!ov.any && big) {
    g.font = "11px system-ui, sans-serif"; g.fillStyle = th.dim; g.textAlign = "center";
    g.fillText("Waiting for data…", L + pw / 2, T + ph / 2);
  }
}
function drawDonut() {
  const r = rep(), th = C(), s = r.split;
  const [g, w, h] = prep($("#c-donut"));
  const parts = [["Gather", s.gather, th.gather], ["Convert", s.convert, th.convert], ["Other", s.other, th.other]];
  const total = parts.reduce((a, p) => a + p[1], 0), cx = w / 2, cy = h / 2, R = Math.min(w, h) / 2 - 4;
  if (!total) { g.strokeStyle = th.grid; g.lineWidth = 16; g.beginPath(); g.arc(cx, cy, R - 8, 0, 6.3); g.stroke(); return; }
  let a = -Math.PI / 2;
  for (const p of parts) {
    const sweep = p[1] / total * Math.PI * 2;
    g.beginPath(); g.arc(cx, cy, R - 8, a, a + sweep); g.strokeStyle = p[2]; g.lineWidth = 16; g.stroke();
    a += sweep;
  }
}
let queued = false, pendingFull = false;
function draw(overlayOnly) {
  const only = overlayOnly === true;
  if (!only) pendingFull = true;
  if (queued || !DATA) return;
  queued = true;
  requestAnimationFrame(() => {
    const onlyOverlay = !pendingFull;
    queued = false;
    pendingFull = false;
    if (!DATA) return;
    if (kind === "compare") { ocharts.filter((c) => !!c.slot === (cmp.mode === "side")).forEach(drawChart); updateReadouts(); return; }
    if (!rep()) return;
    for (const ch of charts) if (!ch.card || !ch.card.hidden) drawChart(ch);
    if (!onlyOverlay) drawDonut();
    updateReadouts();
  });
}

/* ---------- readouts ---------- */
function updateReadouts() {
  for (const ch of kind === "compare" ? [] : charts) {
    if (!ch.card) continue;
    ch.val.textContent = hover !== null ? buffText(ch.row, hover) : "";
  }
  const tip = $("#tip");
  if (hover === null || drag) { tip.hidden = true; return; }
  if (kind === "compare") { compareTip(tip); return; }
  const r = rep(), th = C(), rows = [];
  const hv = at(r.honey.t0, r.honey.step, r.honey.total, hover);
  const i = Math.round((hover - r.honey.t0) / r.honey.step);
  if (hv !== null) {
    const rate = i > 0 ? Math.max(0, hv - r.honey.total[i - 1]) / r.honey.step : 0;
    rows.push(["Honey / sec", fmt(rate)], ["Total honey", fmt(hv)]);
  }
  const bp = at(r.backpack.t0, r.backpack.step, r.backpack.values, hover);
  if (bp !== null) rows.push(["Backpack", pct(bp)]);
  for (const row of r.buffs.rows) {
    if (hidden.has(row.key)) continue;
    const text = buffText(row, hover);
    if (text) rows.push([row.name, text]);
  }
  const html = '<div class="t">' + esc(tipTime(hover)) + "</div>" +
    (rows.length ? rows.map((x) => '<div class="r"><span>' + esc(x[0]) + "</span><span>" + esc(x[1]) + "</span></div>").join("") : '<div class="r"><span>No data here</span></div>');
  tip.innerHTML = html;
  tip.hidden = false;
  placeTip();
  $("#live").textContent = tipTime(hover) + ". " + rows.map((x) => x[0] + " " + x[1]).join(", ");
}
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
let pointer = { x: 0, y: 0 };
function placeTip() {
  const tip = $("#tip"), w = tip.offsetWidth, h = tip.offsetHeight;
  let x = pointer.x + 16, y = pointer.y + 16;
  if (x + w > innerWidth - 8) x = pointer.x - w - 16;
  if (y + h > innerHeight - 8) y = Math.max(8, innerHeight - h - 8);
  tip.style.left = Math.max(8, x) + "px"; tip.style.top = Math.max(8, y) + "px";
}

/* ---------- page content ---------- */
function tile(label, value, sub, cls) {
  return '<div class="tile"><h2>' + esc(label) + '</h2><div class="big">' + esc(value) + '</div><div class="sub ' + (cls || "") + '">' + sub + "</div></div>";
}
function renderStatic() {
  const r = rep(), isHourly = r.kind === "hourly";
  let vs = "&nbsp;";
  if (isHourly) {
    vs = r.vsLast === null ? "No previous hour yet" :
      '<span class="' + (r.vsLast >= 0 ? "up" : "down") + '">' + (r.vsLast >= 0 ? "▲ " : "▼ ") + Math.abs(r.vsLast) + "%</span> vs last hour";
  } else vs = "Since the macro started";
  $("#tiles").innerHTML =
    tile("Honey Earned", fmt(r.earned), vs) +
    tile("Hourly Average", fmt(r.perHour), "Across the session") +
    tile("Current Honey", fmt(r.current), "Started at " + fmt(r.startHoney)) +
    tile("Session Time", fmtDur(r.sessionTime), isHourly ? "Hour of " + clock(r.origin, false) : "Elapsed");
  const s = r.split, total = s.gather + s.convert + s.other, th = C();
  $("#legend").innerHTML = [["Gather", s.gather, th.gather], ["Convert", s.convert, th.convert], ["Other", s.other, th.other]]
    .map((p) => '<li><i style="background:' + p[2] + '"></i><div>' + p[0] + '<div class="d">' + (total ? pct(p[1] / total * 100) : "0%") + " · " + fmtDur(p[1]) + "</div></div></li>").join("");
  $("#split-note").textContent = isHourly ? "This hour" : "Whole session";
  const c = r.counts;
  $("#counts").innerHTML = [["Bosses", c.bosses], ["Bugs", c.bugs], ["Vicious Bees", c.vicious], ["Quests", c.quests], ["Disconnects", c.disconnects]]
    .map((p) => "<dt>" + p[0] + "</dt><dd>" + p[1] + "</dd>").join("");
  $("#bp-note").textContent = "Green is empty, red is full";
}
function buildBuffs() {
  const rows = rep().buffs.rows, key = kind + viewId[kind] + rows.map((x) => x.key).join();
  if (key === builtKey) {
    // a live refresh brings new data for the same buffs
    for (const ch of charts) if (ch.row) ch.row = rows.find((x) => x.key === ch.row.key) || ch.row;
    return;
  }
  builtKey = key;
  charts.length = 2;
  const chips = $("#chips"), cards = $("#cards");
  chips.innerHTML = ""; cards.innerHTML = "";
  const mk = (t, cls, text) => { const e = document.createElement(t); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const icon = (row) => { const i = new Image(18, 18); i.alt = ""; i.src = "report/icon/" + row.icon + ".png"; i.addEventListener("error", () => i.remove()); return i; };
  const bulk = (label, on) => {
    const b = mk("button", "link", label); b.type = "button";
    b.addEventListener("click", () => { rows.forEach((x) => on ? hidden.delete(x.key) : hidden.add(x.key)); saveHidden(); syncHidden(); draw(); });
    return b;
  };
  for (const row of rows) {
    const chip = mk("button", "chip"); chip.type = "button"; chip.dataset.key = row.key;
    chip.append(icon(row), row.name);
    chip.addEventListener("click", () => { hidden.has(row.key) ? hidden.delete(row.key) : hidden.add(row.key); saveHidden(); syncHidden(); draw(); });
    chips.append(chip);
    const card = mk("div", "card"); card.dataset.key = row.key;
    const head = mk("div", "bhead"), name = mk("span", "bname", row.name), val = mk("span", "bval");
    head.append(icon(row), name, val);
    const canvas = mk("canvas", "mini"); canvas.tabIndex = 0; canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", row.name + " uptime over time");
    const sub = mk("div", "bsub");
    card.append(head, canvas, sub); cards.append(card);
    track(canvas); charts.push({ type: "buff", canvas, row, card, val, sub });
  }
  chips.append(bulk("Show All", true), bulk("Hide All", false));
  if (!rows.length) cards.append(mk("div", "empty", "No buffs are being tracked. Pick some in Config under Report Customization."));
  syncHidden();
}
function syncHidden() {
  document.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", String(!hidden.has(c.dataset.key))));
  for (const ch of charts) if (ch.card) ch.card.hidden = hidden.has(ch.row.key);
  refreshSubs();
}
function refreshSubs() {
  for (const ch of charts) {
    if (!ch.card || ch.card.hidden) continue;
    const s = buffStats(ch.row);
    ch.sub.textContent = s.n ? "Up " + pct(s.up) + (s.gup === null ? "" : " · While gathering " + pct(s.gup)) : "No samples in view";
  }
}
function refresh() {
  if (!DATA) return;
  const comparing = kind === "compare", stats = kind === "statistics";
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.kind === kind)));
  renderPick();
  const r = rep();
  $("#compare").hidden = !comparing;
  $("#stats").hidden = !stats;
  $("#zoom").hidden = stats;
  $("#empty").hidden = comparing || stats || !!r;
  $("#main").hidden = comparing || !r;
  $("#zreset").hidden = !zoom;
  $("#export").hidden = comparing || !r;
  if (comparing) { renderCompare(); draw(); return; }
  if (stats) { renderStats(); return; }
  if (!r) return;
  renderStatic(); buildBuffs(); refreshSubs();
  draw();
}
function applyTheme() {
  const th = DATA.theme, root = document.documentElement.style;
  for (const k of Object.keys(th)) root.setProperty("--" + k, th[k]);
  document.querySelector('meta[name="theme-color"]').content = th.bg;
}
function setStatus() {
  const dot = $("#dot"), s = $("#status");
  if (failed) { dot.className = "dot err"; s.textContent = "Can’t reach the macro. Retrying…"; return; }
  if (!DATA) return;
  if (!DATA.updated) { dot.className = "dot"; s.textContent = "Waiting for the first report"; return; }
  const ago = Math.max(0, DATA.now - DATA.updated + (Date.now() - fetchedAt) / 1000);
  const live = ago < 90;
  dot.className = "dot" + (live ? " live" : "");
  s.textContent = live ? "Live · updated " + fmtDur(ago) + " ago" : "Macro idle · last saved " + fmtDur(ago) + " ago";
}
async function load() {
  try {
    const res = await fetch("report/data", { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    DATA = await res.json(); dataVersion++; fetchedAt = Date.now(); failed = false;
    applyTheme(); refresh();
    loadHistory();
    if (kind === "statistics") loadStats();
  } catch (e) { failed = true; }
  setStatus();
}

/* ---------- statistics ---------- */
// stacking order of the columns, bottom first; the names match the Statistics tab in the app
const ST_TIMES = [["gathering_time", "Gathering"], ["converting_time", "Converting"], ["misc_time", "Collecting and planters"], ["bug_run_time", "Bug runs and bosses"]];
const ST_COUNTS = [["bosses", "Boss kills"], ["vicious_bees", "Vicious Bee kills"], ["bug_fights_won", "Bug fights won"], ["quests_completed", "Quests done"], ["planter_harvests", "Planters harvested"], ["disconnects", "Disconnects"]];
let STATS = null, range = "week", statsShown = "", statsDrawn = "";
async function loadStats() {
  try {
    const res = await fetch("report/statistics", { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    const text = await res.text();
    if (text === statsShown) return;
    statsShown = text; STATS = JSON.parse(text);
    if (kind === "statistics") renderStats();
  } catch (e) { failed = true; setStatus(); }
}
const stSum = (list) => Object.fromEntries(ST_TIMES.concat(ST_COUNTS).map(([k]) => [k, list.reduce((n, x) => n + ((x && x[k]) || 0), 0)]));
const stActive = (t) => ST_TIMES.reduce((n, [k]) => n + t[k], 0);
const stAny = (t) => Object.values(t).some((v) => v > 0);
// days are handled as UTC midnights, so daylight saving can't shift them
const stDate = (day) => new Date(day + "T00:00:00Z");
const stKey = (date) => date.toISOString().slice(0, 10);
const stLabel = (day, month) => stDate(day).toLocaleDateString(undefined, month ? { month: "short", year: "numeric", timeZone: "UTC" } : { month: "short", day: "numeric", timeZone: "UTC" });
function stView() {
  if (range === "session") return { totals: stSum([STATS.session.totals]), columns: [], days: [] };
  const recorded = Object.keys(STATS.days).sort(), count = { today: 1, week: 7, month: 30 }[range];
  let first = recorded[0] || STATS.today;
  if (count) { const d = stDate(STATS.today); d.setUTCDate(d.getUTCDate() - count + 1); first = stKey(d); }
  const days = count ? recorded.filter((d) => d >= first && d <= STATS.today) : recorded;
  const totals = stSum(days.map((d) => STATS.days[d]).concat(count ? [] : [STATS.older]));
  const buckets = new Map(), byMonth = !count && stDate(STATS.today) - stDate(first) > 60 * 86400000;
  if (range !== "today") {
    for (const date = stDate(first); stKey(date) <= STATS.today; date.setUTCDate(date.getUTCDate() + 1)) {
      const day = stKey(date), key = byMonth ? day.slice(0, 7) : day;
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(STATS.days[day]);
    }
  }
  const columns = [...buckets].map(([key, list]) => ({ label: stLabel(byMonth ? key + "-01" : key, byMonth), totals: stSum(list) }));
  return { totals, columns, days: days.slice().reverse() };
}
function stMessage(view) {
  if (STATS.newer) return "These statistics were saved by a newer version of the macro. Update to see them.";
  if (STATS.unreadable) return "The statistics file couldn’t be read.";
  if (stAny(view.totals)) return "";
  if (!Object.keys(STATS.days).length && !stAny(stSum([STATS.older]))) return "Nothing recorded yet. Start the macro and totals appear here as it works.";
  return "Nothing recorded " + { session: "in this session yet", today: "today", week: "in the last 7 days", month: "in the last 30 days", lifetime: "yet" }[range] + ".";
}
function renderStats() {
  document.querySelectorAll("[data-range]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.range === range)));
  // the report refreshes often; unchanged numbers keep their focus and tooltip
  if (!STATS || statsDrawn === range + statsShown) return;
  statsDrawn = range + statsShown;
  $("#tip").hidden = true;
  const view = stView(), message = stMessage(view), totals = view.totals, active = stActive(totals);
  $("#st-empty").textContent = message;
  $("#st-empty").hidden = !message;
  $("#st-body").hidden = !!message;
  if (message) return;
  $("#st-total").textContent = fmtDur(active);
  $("#st-legend").innerHTML = ST_TIMES.map(([k, label]) => '<li><i data-stat="' + k + '"></i><div>' + label + '<div class="d">' + (active ? pct(totals[k] / active * 100) : "0%") + " · " + fmtDur(totals[k]) + "</div></div></li>").join("");
  $("#st-counts").innerHTML = ST_COUNTS.map(([k, label]) => "<dt>" + label + "</dt><dd>" + totals[k].toLocaleString() + "</dd>").join("");
  const max = Math.max(0, ...view.columns.map((c) => stActive(c.totals)));
  $("#st-chart-panel").hidden = !max;
  if (max) {
    const focused = Array.from($("#st-chart").children).indexOf(document.activeElement);
    $("#st-scale").textContent = "Tallest column " + fmtDur(max);
    $("#st-chart").replaceChildren(...view.columns.map((c) => {
      const column = document.createElement("button"), stack = document.createElement("span");
      column.type = "button"; column.className = "stcol"; stack.className = "ststack";
      stack.style.height = stActive(c.totals) / max * 100 + "%";
      const lines = ST_TIMES.filter(([k]) => c.totals[k]).map(([k, label]) => [label, fmtDur(c.totals[k])])
        .concat(ST_COUNTS.filter(([k]) => c.totals[k]).map(([k, label]) => [label, c.totals[k].toLocaleString()]));
      column.setAttribute("aria-label", c.label + ": " + (lines.map((x) => x.join(" ")).join(", ") || "nothing recorded"));
      for (const [k] of ST_TIMES) {
        if (!c.totals[k]) continue;
        const part = document.createElement("span");
        part.dataset.stat = k; part.style.flex = c.totals[k] + " 1 0";
        stack.append(part);
      }
      column.append(stack);
      const show = () => {
        const tip = $("#tip"), box = column.getBoundingClientRect();
        tip.innerHTML = '<div class="t">' + esc(c.label) + "</div>" + (lines.map((x) => '<div class="r"><span>' + x[0] + "</span><span>" + esc(x[1]) + "</span></div>").join("") || '<div class="r"><span>Nothing recorded</span></div>');
        tip.hidden = false;
        pointer = { x: box.right, y: box.top };
        placeTip();
      };
      const hide = () => { $("#tip").hidden = true; };
      column.addEventListener("pointerenter", show); column.addEventListener("focus", show);
      column.addEventListener("pointerleave", hide); column.addEventListener("blur", hide);
      return column;
    }));
    if (focused >= 0 && $("#st-chart").children[focused]) $("#st-chart").children[focused].focus();
    $("#st-first").textContent = view.columns[0].label;
    $("#st-last").textContent = view.columns.length > 1 ? view.columns[view.columns.length - 1].label : "";
  }
  $("#st-days-panel").hidden = !view.days.length;
  const dayName = (day) => stDate(day).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
  const names = ["Day"].concat(ST_TIMES.concat(ST_COUNTS).map((x) => x[1]));
  $("#st-table").innerHTML = "<thead><tr>" + names.map((n) => '<th scope="col">' + n + "</th>").join("") + "</tr></thead><tbody>" +
    view.days.map((day) => {
      const t = stSum([STATS.days[day]]);
      return '<tr><th scope="row">' + esc(dayName(day)) + "</th>" + ST_TIMES.map(([k]) => "<td>" + fmtDur(t[k]) + "</td>").join("") + ST_COUNTS.map(([k]) => "<td>" + t[k] + "</td>").join("") + "</tr>";
    }).join("") + "</tbody>";
}
document.querySelectorAll("[data-range]").forEach((b) => b.addEventListener("click", () => { range = b.dataset.range; $("#tip").hidden = true; renderStats(); }));

/* ---------- compare ---------- */
const MAX_PICKS = 5;
const PALETTE = ["#f4ba1b", "#5ec8f2", "#c58bff", "#ff7a6b", "#7ee081"];
const cmp = { scope: "sessions", list: { sessions: [], hours: [] }, picks: { sessions: null, hours: null }, cache: {}, sort: { key: "start", dir: -1 }, buff: "boost", pending: {}, bad: {}, mode: "overlay", side: { a: null, b: null } };
const ocharts = [];
const liveKey = () => (cmp.scope === "sessions" ? "session" : "hourly");
const dateFmt = {};
function dateLabel(epoch) {
  dateFmt.f = dateFmt.f || new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", hourCycle: DATA.timeFormat === 12 ? "h12" : "h23" });
  return dateFmt.f.format(new Date(epoch * 1000));
}
function liveSummary(key) {
  const r = DATA && DATA.hasData ? DATA.reports[key] : null;
  if (!r) return null;
  const duration = key === "session" ? r.sessionTime : Math.max(0, (r.honey.total.length - 1) * r.honey.step);
  return { id: "live-" + key, live: true, start: r.origin, duration, earned: r.earned,
    perHour: key === "session" ? r.perHour : (duration ? r.earned / (duration / 3600) : 0), counts: r.counts };
}
function summaries() {
  const live = liveSummary(liveKey());
  return (live ? [live] : []).concat(cmp.list[cmp.scope]);
}
function entryFor(id) {
  if (id.startsWith("live-")) return DATA && DATA.reports[id.slice(5)] || null;
  return cmp.cache[id] || null;
}
function picks() {
  // the first choice waits for the saved list so it can include the newest past reports
  if (cmp.picks[cmp.scope] === null && cmp.loaded) cmp.picks[cmp.scope] = summaries().slice(0, 3).map((x) => x.id);
  if (cmp.picks[cmp.scope] === null) return summaries().slice(0, 1).map((x) => x.id);
  const known = new Set(summaries().map((x) => x.id));
  return cmp.picks[cmp.scope].filter((id) => known.has(id));
}
// side by side: any hour or session in either box
function sideOptions() {
  const out = [], add = (group, live, list, key) => {
    const l = liveSummary(key);
    if (l) out.push({ id: l.id, group, s: l, text: live });
    for (const x of list) out.push({ id: x.id, group, s: x, text: dateLabel(x.start) + (key === "session" ? " \u00b7 " + fmtDur(x.duration) : "") + " \u00b7 " + fmt(x.earned) + " honey" });
  };
  add("Hours", "This hour (live)", cmp.list.hours, "hourly");
  add("Sessions", "This session (live)", cmp.list.sessions, "session");
  return out;
}
function sideIds() {
  const ids = sideOptions().map((o) => o.id), s = cmp.side;
  const a = ids.includes(s.a) ? s.a : ids[0] || null;
  const b = ids.includes(s.b) ? s.b : ids.find((id) => id !== a) || null;
  // the first choice waits for the saved list so it can start from the last hour
  if (cmp.loaded) { s.a = a; s.b = b; }
  return { a, b };
}
function labelFor(id, e) {
  if (id === "live-hourly") return "This hour";
  if (id === "live-session") return "This session";
  return (e.kind === "hourly" ? "Hour " : "Session ") + dateLabel(e.origin);
}
function sideEntries() {
  const ids = sideIds(), out = [];
  ["a", "b"].forEach((slot, i) => {
    const e = ids[slot] && entryFor(ids[slot]);
    if (e) out.push(Object.assign({}, e, { slot, color: PALETTE[i], label: labelFor(ids[slot], e) }));
  });
  return out;
}
const shown = () => (cmp.mode === "side" ? sideEntries() : pickedEntries());
function pickedEntries() {
  if (!DATA) return [];
  const out = [];
  picks().forEach((id, i) => {
    const e = entryFor(id);
    if (!e) return;
    out.push(Object.assign({}, e, { color: PALETTE[i % PALETTE.length], label: id.startsWith("live-") ? "Live" : dateLabel(e.origin) }));
  });
  return out;
}
const combine = (row) => (row.series.length === 1 ? row.series[0].data :
  row.series[0].data.map((_, i) => (row.series.every((s) => s.data[i] === null) ? null : row.series.reduce((a, s) => a + (s.data[i] || 0), 0))));
const rateOf = (h) => h.total.map((v, i) => (i ? Math.max(0, v - h.total[i - 1]) / h.step : 0));
async function loadHistory() {
  try {
    const res = await fetch("report/history", { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    cmp.list = await res.json();
    cmp.loaded = true;
    if (kind === "compare") {
      renderCompare();
    } else {
      const previous = viewId[kind];
      renderPick();
      if (previous !== viewId[kind]) {
        // Refresh can remove the canvas holding pointer capture before pointerup.
        drag = null; document.body.classList.remove("dragging");
        zoom = null; hover = null; refresh();
      }
    }
  } catch (e) { /* the list stays as it was */ }
}
function fetchEntry(id) {
  if (id.startsWith("live-") || cmp.cache[id]) return Promise.resolve(cmp.cache[id] || null);
  if (cmp.pending[id]) return cmp.pending[id];
  return (cmp.pending[id] = fetch("report/history/" + id, { cache: "no-store" })
    .then((res) => { if (!res.ok) throw new Error(res.status); return res.json(); })
    .then((entry) => { dataVersion++; return (cmp.cache[id] = entry); })
    .catch(() => { cmp.bad[id] = true; return null; })
    .finally(() => { delete cmp.pending[id]; }));
}
function fetchEntries() {
  const ids = cmp.mode === "side" ? Object.values(sideIds()).filter(Boolean) : picks();
  for (const id of ids) {
    if (id.startsWith("live-") || cmp.cache[id] || cmp.pending[id] || cmp.bad[id]) continue;
    fetchEntry(id).then(() => { if (kind === "compare") renderCompare(); });
  }
}
const SORTS = [["start", "Started"], ["duration", "Length"], ["earned", "Honey"], ["perHour", "Per Hour"], ["bosses", "Bosses"], ["bugs", "Bugs"], ["quests", "Quests"], ["disconnects", "Disconnects"]];
function sortValue(x, key) { return key in x ? x[key] : (x.counts ? x.counts[key] : 0); }
function syncBuffSelect(select, entries) {
  const keys = new Map();
  entries.forEach((e) => e.buffs.rows.forEach((r) => keys.set(r.key, r.name)));
  if (!keys.has(cmp.buff)) cmp.buff = keys.keys().next().value || "";
  const options = [...keys].map(([k, n]) => '<option value="' + esc(k) + '">' + esc(n) + "</option>").join("");
  if (select.dataset.options !== options) { select.innerHTML = options; select.dataset.options = options; }
  select.value = cmp.buff;
}
function renderSide() {
  const opts = sideOptions(), ids = sideIds();
  for (const slot of ["a", "b"]) {
    const sel = $("#side-" + slot);
    const html = ["Hours", "Sessions"].map((g) => ({ g, list: opts.filter((o) => o.group === g) })).filter((x) => x.list.length)
      .map((x) => '<optgroup label="' + x.g + '">' + x.list.map((o) => '<option value="' + esc(o.id) + '">' + esc(o.text) + "</option>").join("") + "</optgroup>").join("");
    if (sel.dataset.options !== html) { sel.innerHTML = html; sel.dataset.options = html; }
    sel.value = ids[slot] || "";
    const o = opts.find((x) => x.id === ids[slot]);
    $("#stat-" + slot).textContent = o ? fmt(o.s.earned) + " honey \u00b7 " + fmtDur(o.s.duration) + " \u00b7 " + fmt(o.s.perHour) + " per hour" : "Nothing saved yet";
  }
}
function renderCompare() {
  if (!DATA) return;
  const side = cmp.mode === "side";
  $("#cmp-overlay").hidden = side; $("#side").hidden = !side;
  document.querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === cmp.mode)));
  if (side) { renderSide(); fetchEntries(); syncBuffSelect($("#side-buff"), sideEntries()); draw(); return; }
  const chosen = picks(), full = chosen.length >= MAX_PICKS;
  const rows = summaries().slice().sort((a, b) => (a.live ? -1 : b.live ? 1 : (sortValue(a, cmp.sort.key) - sortValue(b, cmp.sort.key)) * cmp.sort.dir));
  const head = SORTS.map(([key, label]) => '<th scope="col" aria-sort="' + (cmp.sort.key === key ? (cmp.sort.dir > 0 ? "ascending" : "descending") : "none") +
    '"><button type="button" data-sort="' + key + '">' + label + (cmp.sort.key === key ? (cmp.sort.dir > 0 ? " ▲" : " ▼") : "") + "</button></th>").join("");
  $("#cmp-table").innerHTML = '<thead><tr><th scope="col"><span class="sr">Compare</span></th>' + head + "</tr></thead><tbody>" +
    rows.map((x) => {
      const idx = chosen.indexOf(x.id), label = x.live ? "Live" : dateLabel(x.start);
      const c = x.counts;
      return '<tr class="' + (x.live ? "live" : "") + '"><td><input type="checkbox" data-id="' + esc(x.id) + '" aria-label="Compare ' + esc(label) + '"' +
        (idx >= 0 ? " checked" : "") + (full && idx < 0 ? " disabled" : "") + '></td><th scope="row"><i class="sw"' + (idx >= 0 ? ' style="background:' + PALETTE[idx % PALETTE.length] + '"' : "") + "></i>" +
        esc(x.live ? dateLabel(x.start) : label) + (x.live ? '<span class="tag">Live</span>' : "") + "</th><td>" + fmtDur(x.duration) + "</td><td>" + fmt(x.earned) + "</td><td>" + fmt(x.perHour) +
        "</td><td>" + c.bosses + "</td><td>" + c.bugs + "</td><td>" + c.quests + "</td><td>" + c.disconnects + "</td></tr>";
    }).join("") + "</tbody>";
  $("#cmp-note").textContent = rows.length ? "Tick up to " + MAX_PICKS + " to draw them on the same graphs. The last " + (cmp.scope === "sessions" ? "10 sessions" : "24 hours") + " are kept." :
    "Nothing saved yet. " + (cmp.scope === "sessions" ? "A session is saved when the next one starts, if it ran at least 5 minutes." : "An hour is saved at the top of each hour while the macro runs.");
  document.querySelectorAll(".seg button[data-scope]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.scope === cmp.scope)));
  fetchEntries();
  const entries = pickedEntries();
  $("#cmp-legend").innerHTML = entries.map((e) => '<li><i class="sw" style="background:' + e.color + '"></i>' + esc(e.label) + " · " + fmt(e.earned) + " honey</li>").join("");
  syncBuffSelect($("#cmp-buff"), entries);
  draw();
}
function compareTip(tip) {
  const rows = shown().map((e) => {
    const parts = [];
    const hv = at(e.honey.t0, e.honey.step, e.honey.total, hover);
    const i = Math.round((hover - e.honey.t0) / e.honey.step);
    if (hv !== null) parts.push(fmt(i > 0 ? Math.max(0, hv - e.honey.total[i - 1]) / e.honey.step : 0) + "/s");
    const bp = at(e.backpack.t0, e.backpack.step, e.backpack.values, hover);
    if (bp !== null) parts.push(pct(bp));
    const row = e.buffs.rows.find((x) => x.key === cmp.buff);
    if (row) { const text = buffText(row, hover, e.buffs); if (text) parts.push(text); }
    return '<div class="c"><div class="n"><i class="sw" style="background:' + e.color + '"></i>' + esc(e.label) + '</div><div class="v">' + esc(parts.join(" · ") || "No data") + "</div></div>";
  });
  tip.innerHTML = '<div class="t">' + esc(fmtDur(hover) + " in") + "</div>" + (rows.join("") || '<div class="r"><span>Pick reports to compare</span></div>');
  tip.hidden = false;
  placeTip();
}
$("#cmp-table").addEventListener("click", (e) => {
  const b = e.target.closest("[data-sort]");
  if (!b) return;
  cmp.sort = { key: b.dataset.sort, dir: cmp.sort.key === b.dataset.sort ? -cmp.sort.dir : -1 };
  renderCompare();
});
$("#cmp-table").addEventListener("change", (e) => {
  const box = e.target.closest("input[data-id]");
  if (!box) return;
  const list = picks().filter((id) => id !== box.dataset.id);
  if (box.checked) list.push(box.dataset.id);
  cmp.picks[cmp.scope] = list.slice(0, MAX_PICKS);
  renderCompare();
});
document.querySelectorAll(".seg button[data-scope]").forEach((b) => b.addEventListener("click", () => { cmp.scope = b.dataset.scope; zoom = null; renderCompare(); }));
document.querySelectorAll(".seg button[data-mode]").forEach((b) => b.addEventListener("click", () => { cmp.mode = b.dataset.mode; zoom = null; hover = null; refresh(); }));
for (const id of ["#cmp-buff", "#side-buff"]) $(id).addEventListener("change", (e) => { cmp.buff = e.target.value; renderCompare(); });

/* ---------- viewing a saved hour or session ---------- */
function pickOptions() {
  const sess = kind === "session";
  return [{ id: "live", text: sess ? "This session (live)" : "This hour (live)" }].concat(cmp.list[sess ? "sessions" : "hours"].map((x) => ({
    id: x.id, text: dateLabel(x.start) + (sess ? " \u00b7 " + fmtDur(x.duration) : "") + " \u00b7 " + fmt(x.earned) + " honey" })));
}
function renderPick() {
  const box = $("#pick");
  const opts = kind === "compare" || kind === "statistics" || !DATA ? [] : pickOptions();
  box.hidden = opts.length < 2;
  if (box.hidden) { if (kind !== "compare") viewId[kind] = "live"; return; }
  if (!opts.some((o) => o.id === viewId[kind])) viewId[kind] = "live";
  const sel = $("#pick-sel"), html = opts.map((o) => '<option value="' + esc(o.id) + '">' + esc(o.text) + "</option>").join("");
  if (sel.dataset.options !== html) { sel.innerHTML = html; sel.dataset.options = html; }
  sel.value = viewId[kind];
  const i = opts.findIndex((o) => o.id === viewId[kind]);
  $("#pick-newer").disabled = i <= 0; $("#pick-older").disabled = i >= opts.length - 1;
  $("#pick-note").textContent = viewId[kind] === "live" ? "" : "Saved report";
}
async function choosePick(id) {
  const k = kind;
  if (id === viewId[k]) return;
  if (id !== "live" && !(await fetchEntry(id))) { renderPick(); return; }
  viewId[k] = id;
  if (k !== kind) return;
  zoom = null; hover = null; refresh();
}
const stepPick = (d) => {
  const opts = pickOptions(), i = opts.findIndex((o) => o.id === viewId[kind]), n = opts[i + d];
  if (n) choosePick(n.id);
};
$("#pick-sel").addEventListener("change", (e) => choosePick(e.target.value));
$("#pick-older").addEventListener("click", () => stepPick(1));
$("#pick-newer").addEventListener("click", () => stepPick(-1));

/* ---------- interaction ---------- */
function timeAt(ch, clientX) {
  const rect = ch.canvas.getBoundingClientRect(), g = ch.geo;
  const f = (clientX - rect.left - g.L) / g.pw;
  return g.v0 + Math.min(1, Math.max(0, f)) * (g.v1 - g.v0);
}
function track(canvas) {
  const find = () => charts.concat(ocharts).find((c) => c.canvas === canvas);
  canvas.addEventListener("pointermove", (e) => {
    const ch = find(); if (!ch || !ch.geo) return;
    pointer = { x: e.clientX, y: e.clientY };
    hover = timeAt(ch, e.clientX);
    if (drag) drag.b = hover;
    draw(true);
  });
  canvas.addEventListener("pointerleave", () => { if (!drag) { hover = null; draw(true); } });
  canvas.addEventListener("pointerdown", (e) => {
    const ch = find();
    if (!ch || !ch.geo || e.button !== 0 || e.pointerType === "touch") return;
    const t = timeAt(ch, e.clientX);
    drag = { a: t, b: t, x: e.clientX, ch };
    canvas.setPointerCapture(e.pointerId);
    document.body.classList.add("dragging");
  });
  const end = (e) => {
    if (!drag) return;
    const moved = Math.abs(e.clientX - drag.x) > 8, a = Math.min(drag.a, drag.b), b = Math.max(drag.a, drag.b);
    drag = null; document.body.classList.remove("dragging");
    if (moved && e.type !== "pointercancel") setZoom([a, Math.max(b, a + 30)]);
    else draw(true);
  };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  canvas.addEventListener("dblclick", () => setZoom(null));
  canvas.addEventListener("keydown", (e) => {
    const [v0, v1] = view(find()), step = (v1 - v0) / 80;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const base = hover === null ? (v0 + v1) / 2 : hover;
      hover = Math.min(v1, Math.max(v0, base + (e.key === "ArrowRight" ? step : -step)));
      const rect = canvas.getBoundingClientRect(); pointer = { x: rect.left + rect.width / 2, y: rect.top };
      draw(true);
    } else if (e.key === "Escape") { hover = null; draw(true); }
  });
}
function setZoom(z) {
  const full = fullRange();
  if (z) {
    const a = Math.max(full[0], z[0]), b = Math.min(full[1], z[1]);
    z = b - a < 30 || (a <= full[0] && b >= full[1]) ? null : [a, b];
  }
  zoom = z; refresh();
}
function zoomBy(factor) {
  const [v0, v1] = view(), mid = hover !== null && hover >= v0 && hover <= v1 ? hover : (v0 + v1) / 2;
  const span = (v1 - v0) * factor, f = (mid - v0) / (v1 - v0);
  setZoom([mid - span * f, mid + span * (1 - f)]);
}
/* ---------- export ---------- */
const pad2 = (n) => String(n).padStart(2, "0");
const stamp = (d) => d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
function reportRows(r) {
  // one row per sample time; honey and backpack are per minute, buffs every few seconds
  const cols = [], times = new Set(), cells = new Map();
  const add = (name, t0, step, arr) => {
    cols.push(name);
    arr.forEach((v, i) => {
      if (v === null || v === undefined) return;
      const t = Math.round(t0 + i * step);
      times.add(t);
      if (!cells.has(t)) cells.set(t, {});
      cells.get(t)[name] = v;
    });
  };
  const rate = rateOf(r.honey).map((v, i) => (i ? Math.round(v * 100) / 100 : null));
  add("honey", r.honey.t0, r.honey.step, r.honey.total);
  add("honey_per_sec", r.honey.t0, r.honey.step, rate);
  add("backpack_percent", r.backpack.t0, r.backpack.step, r.backpack.values);
  add("gathering", r.buffs.t0, r.buffs.step, r.buffs.gather);
  for (const row of r.buffs.rows) {
    for (const s of row.series) add(row.name + (s.name ? " " + s.name : ""), r.buffs.t0, r.buffs.step, s.data);
  }
  const out = [["time", "seconds"].concat(cols)];
  for (const t of [...times].sort((a, b) => a - b)) {
    const row = cells.get(t);
    out.push([stamp(new Date((r.origin + t) * 1000)), t].concat(cols.map((c) => (c in row ? row[c] : ""))));
  }
  return out;
}
const csvCell = (v) => (/[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v));
function save(name, type, text) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function exportReport(format) {
  const r = rep();
  if (!r) return;
  const name = "fuzzy-" + r.kind + "-report-" + stamp(new Date(r.origin * 1000)).replace(/:/g, "-").replace(" ", "_") + "." + format;
  if (format === "csv") save(name, "text/csv", reportRows(r).map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n");
  else save(name, "application/json", JSON.stringify(Object.assign({ exported: stamp(new Date()) }, r), null, 2));
}

function setKind(k) {
  if (k === kind) return;
  kind = k; zoom = null; hover = null; $("#tip").hidden = true;
  if (k === "compare") loadHistory();
  if (k === "statistics") loadStats();
  history.replaceState(null, "", "#" + k);
  refresh();
}

$("#tab-hourly").addEventListener("click", () => setKind("hourly"));
$("#tab-session").addEventListener("click", () => setKind("session"));
$("#tab-compare").addEventListener("click", () => setKind("compare"));
$("#tab-statistics").addEventListener("click", () => setKind("statistics"));
$("#zin").addEventListener("click", () => zoomBy(.5));
$("#zout").addEventListener("click", () => zoomBy(2));
$("#zreset").addEventListener("click", () => setZoom(null));
$("#x-csv").addEventListener("click", () => exportReport("csv"));
$("#x-json").addEventListener("click", () => exportReport("json"));
window.addEventListener("hashchange", () => setKind(kindFromHash()));
window.addEventListener("resize", draw);
window.addEventListener("pointermove", (e) => { if (drag) pointer = { x: e.clientX, y: e.clientY }; });
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
charts.push({ type: "honey", canvas: $("#c-honey") }, { type: "bp", canvas: $("#c-bp") });
track($("#c-honey")); track($("#c-bp"));
for (const [id, type] of [["#o-honey", "ohoney"], ["#o-bp", "obp"], ["#o-buff", "obuff"]]) {
  ocharts.push({ type, canvas: $(id) });
  track($(id));
}
$("#sidegrid").innerHTML = ["a", "b"].map((s, i) => {
  const who = i ? "second" : "first", canvas = (id, cls, what) => '<canvas class="' + cls + '" id="s-' + s + "-" + id + '" tabindex="0" role="img" aria-label="' + what + " for the " + who + ' report"></canvas>';
  return '<section class="panel sidepane"><header><label class="sel"><i class="sw" style="background:' + PALETTE[i] + '"></i><select id="side-' + s + '" aria-label="' + (i ? "Second" : "First") + ' report"></select></label></header>' +
    '<p class="stat" id="stat-' + s + '"></p><h2>Honey per Second</h2>' + canvas("honey", "big", "Honey per second") +
    "<h2>Backpack</h2>" + canvas("bp", "bp", "Backpack fill") + "<h2>Buff Uptime</h2>" + canvas("buff", "bp", "Buff uptime") + "</section>";
}).join("");
for (const s of ["a", "b"]) {
  for (const [id, type] of [["honey", "ohoney"], ["bp", "obp"], ["buff", "obuff"]]) {
    const canvas = $("#s-" + s + "-" + id);
    ocharts.push({ type, slot: s, canvas });
    track(canvas);
  }
  $("#side-" + s).addEventListener("change", (e) => { cmp.side[s] = e.target.value; zoom = null; hover = null; renderCompare(); });
}
new ResizeObserver(draw).observe(document.body);
load();
setInterval(() => { if (!document.hidden) load(); }, 15000);
setInterval(setStatus, 5000);
</script>
</body>
</html>
"""
