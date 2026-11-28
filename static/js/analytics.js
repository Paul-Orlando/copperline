// Analytics: My performance. Every figure comes from the server's metrics module; this file
// only formats and draws them (the donut's arcs and the chart's lines are drawing, not figures).

import { getJSON } from "./api.js";
import { $, cell, cssVar, el } from "./dom.js";
import { money, pct, shares, signedMoney, signedPct, timeOfDay } from "./format.js";
import { on, state } from "./state.js";

const SVG = "http://www.w3.org/2000/svg";
let range = "1D"; // the performance range shown: 1H, 6H, 1D or All
let grouping = "by_holding"; // the allocation view: by_holding or by_sector
let data = null; // the last /api/analytics response
let chart = null; // the performance chart (Lightweight Charts), made on first use
let lines = null; // its two series: you and the benchmark

/** A list of figures: [label, value, tone] rows as <dt>/<dd> pairs. */
function figures(dl, rows) {
  dl.replaceChildren(
    ...rows.map(([label, value, tone]) => {
      const div = el("div");
      div.append(el("dt", "", label), el("dd", `num ${tone || ""}`, value));
      return div;
    }),
  );
}

/** The colour class for a signed figure: up, down or none. */
function tone(value) {
  return value > 0 ? "up" : value < 0 ? "down" : "";
}

/** "None yet" for a missing figure, otherwise the figure formatted. */
const orNone = (value, format) => (value === null || value === undefined ? "None yet" : format(value));

// --- performance --------------------------------------------------------------------------------

/** Create the performance chart on first use (or say it couldn't load). */
function ensureChart() {
  if (chart) return true;
  const lib = window.LightweightCharts;
  const box = $("perf-chart");
  if (!lib) {
    box.replaceChildren(el("p", "chart-fallback", "The chart couldn't load; the figures and the data table still work."));
    return false;
  }
  chart = lib.createChart(box, {
    autoSize: true,
    layout: {
      background: { type: "solid", color: cssVar("--surface") },
      textColor: cssVar("--muted"),
      fontFamily: getComputedStyle(document.body).fontFamily,
      attributionLogo: false,
    },
    grid: { vertLines: { color: cssVar("--surface-2") }, horzLines: { color: cssVar("--surface-2") } },
    rightPriceScale: { borderColor: cssVar("--border") },
    timeScale: { borderColor: cssVar("--border"), timeVisible: true, secondsVisible: false },
    localization: {
      priceFormatter: (v) => `${v.toFixed(2)}%`,
      timeFormatter: (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    },
    handleScroll: false,
    handleScale: false,
  });
  lines = {
    you: chart.addSeries(lib.LineSeries, { color: cssVar("--copper"), lineWidth: 2, priceLineVisible: false }),
    bench: chart.addSeries(lib.LineSeries, {
      color: cssVar("--muted"),
      lineWidth: 2,
      lineStyle: 2,
      priceLineVisible: false,
    }),
  };
  return true;
}

/** Recolour the chart for night or day mode. */
function restyle() {
  if (!chart) return;
  chart.applyOptions({
    layout: { background: { type: "solid", color: cssVar("--surface") }, textColor: cssVar("--muted") },
    grid: { vertLines: { color: cssVar("--surface-2") }, horzLines: { color: cssVar("--surface-2") } },
  });
  lines.you.applyOptions({ color: cssVar("--copper") });
  lines.bench.applyOptions({ color: cssVar("--muted") });
}

const RANGE_WORDS = { "1H": "the last hour", "6H": "the last 6 hours", "1D": "the last day", All: "since you started" };

/** Figures, the chart, its summary sentence and its data table for one range. */
function renderPerformance(p) {
  figures($("perf-figures"), [
    ["Total value", money(p.total_value)],
    ["Total return", signedPct(p.total_return_pct), tone(p.total_return_pct)],
    ["Today", signedPct(p.today_return_pct), tone(p.today_return_pct)],
    [`Change, ${range}`, signedPct(p.range_return_pct), tone(p.range_return_pct)],
    [`Benchmark, ${range}`, signedPct(p.range_benchmark_pct), tone(p.range_benchmark_pct)],
  ]);
  for (const button of document.querySelectorAll("[data-range]")) {
    button.setAttribute("aria-pressed", String(button.dataset.range === p.range));
  }
  $("perf-bench-label").textContent = p.benchmark_label;
  const words = RANGE_WORDS[p.range];
  const trades = data.trades.length;
  const summary =
    `Over ${words}, your portfolio changed ${signedPct(p.range_return_pct)} and the benchmark ` +
    `(VOO, simulated) changed ${signedPct(p.range_benchmark_pct)}. Since you started with $10,000.00, ` +
    `your total return is ${signedPct(p.total_return_pct)}.` +
    (trades ? "" : " Your value stays at $10,000.00 until your first trade.");
  $("perf-summary").textContent = summary;
  if (ensureChart()) {
    lines.you.setData(p.points.map((x) => ({ time: x.time, value: x.return_pct })));
    lines.bench.setData(p.points.map((x) => ({ time: x.time, value: x.benchmark_pct })));
    chart.timeScale().fitContent();
    $("perf-chart").setAttribute("aria-label", `Performance chart. ${summary}`);
  }
  $("perf-table").querySelector("tbody").replaceChildren(
    ...p.table.map((x) => {
      const tr = el("tr");
      tr.append(
        cell(timeOfDay(new Date(x.time * 1000).toISOString())),
        cell(money(x.value), "r num"),
        cell(signedPct(x.return_pct), "r num"),
        cell(signedPct(x.benchmark_pct), "r num"),
      );
      return tr;
    }),
  );
}

// --- allocation ---------------------------------------------------------------------------------

/** The donut, its table and the concentration level, by holding or by sector. */
function renderAllocation(a) {
  const rows = a[grouping];
  const svg = $("alloc-donut");
  const radius = 58;
  const length = 2 * Math.PI * radius;
  let offset = 0;
  const arcs = [];
  rows.forEach((row, i) => {
    const share = (row.weight_pct / 100) * length; // drawing only: the share comes from the server
    const arc = document.createElementNS(SVG, "circle");
    arc.setAttribute("cx", "80");
    arc.setAttribute("cy", "80");
    arc.setAttribute("r", String(radius));
    arc.setAttribute("class", `donut-seg ${row.label === "Cash" ? "seg-cash" : `seg-${i % 8}`}`);
    arc.setAttribute("stroke-dasharray", `${share} ${length - share}`);
    arc.setAttribute("stroke-dashoffset", String(-offset));
    arc.setAttribute("transform", "rotate(-90 80 80)");
    arcs.push(arc);
    offset += share;
  });
  const center = document.createElementNS(SVG, "text");
  center.setAttribute("x", "80");
  center.setAttribute("y", "86");
  center.setAttribute("class", "donut-label");
  center.textContent = `Cash ${pct(a.cash_weight_pct)}`;
  svg.replaceChildren(...arcs, center);

  const head = $("alloc-table").querySelector("thead th");
  head.textContent = grouping === "by_holding" ? "Holding" : "Sector";
  $("alloc-table").querySelector("tbody").replaceChildren(
    ...rows.map((row, i) => {
      const tr = el("tr");
      const name = el("td");
      const key = el("span", `key ${row.label === "Cash" ? "seg-cash" : `seg-${i % 8}`}`);
      key.setAttribute("aria-hidden", "true");
      name.append(key, document.createTextNode(row.label));
      tr.append(name, cell(money(row.value), "r num"), cell(pct(row.weight_pct), "r num"));
      return tr;
    }),
  );
  for (const button of document.querySelectorAll("[data-alloc]")) {
    button.setAttribute("aria-pressed", String(button.dataset.alloc === grouping));
  }
  const c = a.concentration;
  const p = $("alloc-concentration");
  p.replaceChildren();
  const level = el("strong", `level level-${c.level.toLowerCase()}`, `Concentration: ${c.level}.`);
  const detail = c.largest
    ? ` Your largest holding, ${c.largest}, is ${pct(c.largest_weight_pct)} of your portfolio. `
    : " You hold only cash. ";
  p.append(level, document.createTextNode(detail), el("span", "muted", c.rule));
}

// --- P&L, stats, you vs the AI ------------------------------------------------------------------

/** Realised and unrealised P&L, best and worst positions, and P&L by ticker. */
function renderPnl(pnl) {
  figures($("pnl-figures"), [
    ["Realised P&L", signedMoney(pnl.realized_pnl), tone(pnl.realized_pnl)],
    ["Unrealised P&L", `${signedMoney(pnl.unrealized_pnl)} (${signedPct(pnl.unrealized_pnl_pct)})`, tone(pnl.unrealized_pnl)],
    ["Best position", pnl.best_position ? `${pnl.best_position.ticker} ${signedPct(pnl.best_position.unrealized_pnl_pct)}` : "None yet"],
    ["Worst position", pnl.worst_position ? `${pnl.worst_position.ticker} ${signedPct(pnl.worst_position.unrealized_pnl_pct)}` : "None yet"],
  ]);
  const rows = pnl.by_ticker.map((r) => {
    const tr = el("tr");
    tr.append(
      cell(r.held ? r.ticker : `${r.ticker} (sold)`),
      cell(signedMoney(r.realized_pnl), `r num ${tone(r.realized_pnl)}`),
      cell(signedMoney(r.unrealized_pnl), `r num ${tone(r.unrealized_pnl)}`),
      cell(signedMoney(r.total_pnl), `r num ${tone(r.total_pnl)}`),
    );
    return tr;
  });
  $("pnl-table").querySelector("tbody").replaceChildren(...rows);
  $("pnl-table").hidden = rows.length === 0;
  $("pnl-empty").hidden = rows.length > 0;
}

/** Win rate, average gain and loss, best and worst trade, drawdown, trades per day. */
function renderStats(s) {
  const trade = (t) => `${t.ticker} ${signedMoney(t.realized_pnl)}`;
  figures($("stats-figures"), [
    ["Win rate", s.win_rate_pct === null ? "No closed trades yet" : `${pct(s.win_rate_pct)} (${s.wins} of ${s.closed_trades})`],
    ["Average gain", orNone(s.average_gain, money), "up"],
    ["Average loss", orNone(s.average_loss, signedMoney), "down"],
    ["Best trade", orNone(s.best_trade, trade)],
    ["Worst trade", orNone(s.worst_trade, trade)],
    ["Largest drawdown", pct(s.max_drawdown_pct)],
    ["Trades per day", s.trades_per_day.toFixed(2)],
  ]);
  $("stats-rule").textContent = `${s.closed_rule} The drawdown is the biggest fall from a peak in your portfolio's value to a later low.`;
}

/** Your trades against Copper's, and the card counts and rates. */
function renderAi(v) {
  const rate = (x) => (x === null ? "—" : pct(x));
  const rows = [
    ["Trades", v.you.trades, v.ai.trades],
    ["Closed trades", v.you.closed_trades, v.ai.closed_trades],
    ["Realised P&L", signedMoney(v.you.realized_pnl), signedMoney(v.ai.realized_pnl)],
    ["Win rate", rate(v.you.win_rate_pct), rate(v.ai.win_rate_pct)],
  ];
  $("ai-table").querySelector("tbody").replaceChildren(
    ...rows.map(([label, you, ai]) => {
      const tr = el("tr");
      const th = el("th", "", label);
      th.scope = "row";
      tr.append(th, cell(String(you), "r num"), cell(String(ai), "r num"));
      return tr;
    }),
  );
  const c = v.cards;
  figures($("ai-cards"), [
    ["Cards proposed", String(c.proposed)],
    ["Approved by you", String(c.approved_by_you)],
    ["Auto-executed", String(c.auto_executed)],
    ["Declined", String(c.declined)],
    ["Approval rate", rate(c.approval_rate_pct)],
    ["Decline rate", rate(c.decline_rate_pct)],
  ]);
  $("ai-rule").textContent =
    `${v.rule} ${c.rates_rule}` + (c.proposed ? "" : " No cards yet: ask Copper for a trade to see how its trades compare.");
}

// --- trade history ------------------------------------------------------------------------------

/** The trade-history filters as chosen. */
function filters() {
  return {
    ticker: $("filter-ticker").value,
    side: $("filter-side").value,
    source: $("filter-source").value,
  };
}

/** The trade-history table for the filters, and the CSV link with the same filters. */
function renderTrades() {
  const f = filters();
  const all = data.trades;
  const tickers = [...new Set(all.map((t) => t.ticker))].sort();
  const select = $("filter-ticker");
  const keep = select.value;
  select.replaceChildren(el("option", "", "All tickers"), ...tickers.map((t) => el("option", "", t)));
  select.options[0].value = "";
  select.value = tickers.includes(keep) ? keep : "";
  const shown = all.filter(
    (t) => (!f.ticker || t.ticker === f.ticker) && (!f.side || t.side === f.side) && (!f.source || t.source === f.source),
  );
  $("trades-table").querySelector("tbody").replaceChildren(
    ...shown.map((t) => {
      const tr = el("tr");
      tr.append(
        cell(timeOfDay(t.time)),
        cell(t.ticker),
        cell(t.side === "buy" ? "Buy" : "Sell"),
        cell(shares(t.quantity), "r num"),
        cell(money(t.price), "r num"),
        cell(t.realized_pnl === null ? "—" : signedMoney(t.realized_pnl), `r num ${tone(t.realized_pnl)}`),
        cell(t.source_label),
      );
      return tr;
    }),
  );
  $("trades-table").hidden = shown.length === 0;
  $("trades-empty").hidden = all.length > 0;
  $("trades-count").textContent = all.length
    ? `Showing ${shown.length} of ${all.length} fills.`
    : "";
  const params = new URLSearchParams(Object.entries(f).filter(([, v]) => v));
  $("trades-csv").href = `/api/analytics/trades.csv${params.size ? `?${params}` : ""}`;
}

// --- loading ------------------------------------------------------------------------------------

/** True while the Analytics screen is showing (desktop page or phone view). */
function visible() {
  return document.body.dataset.page === "analytics" || document.body.dataset.view === "analytics";
}

/** Fetch the analytics for the current range and draw every section. */
export async function load() {
  const res = await getJSON(`/api/analytics?range=${encodeURIComponent(range)}`);
  if (!res.ok) return;
  data = res.data;
  renderPerformance(data.performance);
  renderAllocation(data.allocation);
  renderPnl(data.pnl);
  renderStats(data.stats);
  renderAi(data.you_vs_ai);
  renderTrades();
}

/** Wire the range, allocation and filter controls, and refresh while the screen is open. */
export function init() {
  for (const button of document.querySelectorAll("[data-range]")) {
    button.addEventListener("click", () => {
      range = button.dataset.range;
      load();
    });
  }
  for (const button of document.querySelectorAll("[data-alloc]")) {
    button.addEventListener("click", () => {
      grouping = button.dataset.alloc;
      if (data) renderAllocation(data.allocation);
    });
  }
  $("trades-filters").addEventListener("change", () => data && renderTrades());
  const refresh = () => visible() && load();
  on("page", refresh);
  on("view", refresh);
  for (const event of ["filled", "notices", "reset", "orders-changed"]) {
    on(event, refresh);
  }
  // Values follow simulated prices: a calm refresh while the screen is open.
  window.setInterval(() => {
    if (document.visibilityState === "visible" && state.portfolio) refresh();
  }, 15000);
  on("theme", restyle);
}
