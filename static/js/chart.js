// Ticker header and live chart (Lightweight Charts, loaded from a pinned CDN build).

import { getJSON } from "./api.js";
import { money, renderChange, signedMoney, signedPct } from "./format.js";
import { on, state } from "./state.js";

let chart = null;
let series = null;
let lastTime = 0;
let loadedTicker = null;

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function localTime(seconds) {
  return new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function ensureChart() {
  if (chart) return true;
  const container = document.getElementById("chart");
  const lib = window.LightweightCharts;
  if (!lib) {
    container.replaceChildren();
    const note = document.createElement("p");
    note.className = "chart-fallback";
    note.textContent = "The chart couldn't load. Prices and trading still work.";
    container.append(note);
    return false;
  }
  chart = lib.createChart(container, {
    autoSize: true,
    layout: {
      background: { type: "solid", color: cssVar("--surface") },
      textColor: cssVar("--muted"),
      fontFamily: getComputedStyle(document.body).fontFamily,
      attributionLogo: false, // attribution is shown as a link under the chart
    },
    grid: {
      vertLines: { color: cssVar("--surface-2") },
      horzLines: { color: cssVar("--surface-2") },
    },
    rightPriceScale: { borderColor: cssVar("--border") },
    timeScale: {
      borderColor: cssVar("--border"),
      timeVisible: true,
      secondsVisible: false,
      tickMarkFormatter: (time) => localTime(time),
    },
    localization: { timeFormatter: (time) => localTime(time), priceFormatter: (p) => money(p) },
  });
  series = chart.addSeries(lib.AreaSeries, {
    lineColor: cssVar("--copper"),
    topColor: "rgba(200, 119, 58, 0.28)",
    bottomColor: "rgba(200, 119, 58, 0.02)",
    lineWidth: 2,
    priceFormat: { type: "price", precision: 2, minMove: 0.01 },
  });
  return true;
}

function renderHeader() {
  const quote = state.quotes.get(state.selected);
  document.getElementById("ticker-symbol").textContent = state.selected || "—";
  document.getElementById("ticker-name").textContent = state.names.get(state.selected) || "";
  if (!quote) return;
  document.getElementById("ticker-sector").textContent = quote.sector;
  document.getElementById("ticker-price").textContent = money(quote.price);
  renderChange(document.getElementById("ticker-change"), quote.change, [
    signedMoney(quote.change),
    `(${signedPct(quote.change_pct)})`,
  ]);
}

async function loadHistory(ticker) {
  if (!ensureChart()) return;
  const res = await getJSON(`/api/history?tickers=${encodeURIComponent(ticker)}`);
  if (!res.ok || ticker !== state.selected) return;
  const points = res.data.history[ticker] || [];
  series.setData(points);
  lastTime = points.length ? points[points.length - 1].time : 0;
  loadedTicker = ticker;
  chart.timeScale().fitContent();
  document
    .getElementById("chart")
    .setAttribute("aria-label", `${ticker} simulated price chart for the last 24 hours`);
}

function tick() {
  if (!series || loadedTicker !== state.selected || state.serverTime === null) return;
  const quote = state.quotes.get(state.selected);
  if (!quote) return;
  const minute = Math.max(lastTime, Math.floor(state.serverTime / 60) * 60);
  series.update({ time: minute, value: quote.price });
  lastTime = minute;
}

export function init() {
  on("selected", (ticker) => {
    renderHeader();
    loadHistory(ticker);
  });
  on("prices", () => {
    renderHeader();
    tick();
  });
}
