// Ticker header and live chart (Lightweight Charts, loaded from a pinned CDN build).

import { getJSON } from "./api.js";
import { cssVar } from "./dom.js";
import { money, renderChange, signedMoney, signedPct } from "./format.js";
import { on, state } from "./state.js";

let chart = null; // the Lightweight Charts instance, made on first use
let series = null; // the area series of 1-minute prices
let markers = null; // arrows where simulated headlines moved the price
let tag = null; // the current-price tag, drawn in the plot so it never covers axis labels
const ROOM_PX = 104; // empty space right of the last bar, so marker text and the tag fit
let lastTime = 0; // the last minute drawn (live updates never go back in time)
let loadedTicker = null; // whose history is on the chart

/** A unix time as the visitor's local hours and minutes. */
function localTime(seconds) {
  return new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Create the price chart on first use (or say it couldn't load). */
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
    lastValueVisible: false, // replaced by our own tag (placeTag), which can't hide axis labels
  });
  if (lib.createSeriesMarkers) markers = lib.createSeriesMarkers(series, []);
  tag = document.createElement("span");
  tag.className = "chart-price-tag num";
  tag.setAttribute("aria-hidden", "true"); // the price is in the header for screen readers
  container.append(tag);
  chart.timeScale().subscribeVisibleLogicalRangeChange(() => window.requestAnimationFrame(placeTag));
  window.addEventListener("resize", () => {
    fitWithRoom();
    window.requestAnimationFrame(placeTag);
  });
  return true;
}

/** Fit the day's points, leaving ROOM_PX empty on the right for marker text and the tag. */
function fitWithRoom() {
  if (!chart || !series) return;
  const count = series.data().length;
  const width = chart.timeScale().width();
  if (count < 2 || width <= ROOM_PX * 2) {
    chart.timeScale().fitContent();
    return;
  }
  const extra = Math.ceil((ROOM_PX * count) / (width - ROOM_PX));
  chart.timeScale().setVisibleLogicalRange({ from: 0, to: count - 1 + extra });
}

/** The price tag sits at the current price, just inside the plot, left of the price axis. */
function placeTag() {
  if (!tag || !series) return;
  const quote = state.quotes.get(state.selected);
  const y = quote ? series.priceToCoordinate(quote.price) : null;
  if (y === null || y === undefined) {
    tag.hidden = true;
    return;
  }
  tag.hidden = false;
  tag.textContent = money(quote.price);
  tag.style.right = `${chart.priceScale("right").width() + 4}px`;
  tag.style.top = `${Math.round(y - tag.offsetHeight / 2)}px`;
}

/** Day and night mode: the chart takes its colours from the theme's CSS variables. */
function restyle() {
  if (!chart) return;
  chart.applyOptions({
    layout: { background: { type: "solid", color: cssVar("--surface") }, textColor: cssVar("--muted") },
    grid: { vertLines: { color: cssVar("--surface-2") }, horzLines: { color: cssVar("--surface-2") } },
    rightPriceScale: { borderColor: cssVar("--border") },
    timeScale: { borderColor: cssVar("--border") },
  });
  series.applyOptions({ lineColor: cssVar("--copper") });
  renderMarkers();
  placeTag();
}

/** Arrows on the chart where simulated headlines moved the selected ticker. */
function renderMarkers() {
  if (!markers || loadedTicker !== state.selected) return 0;
  const mine = state.events
    .filter((e) => e.ticker === state.selected)
    .map((e) => ({
      time: Math.floor(e.time / 60) * 60,
      position: e.move_pct > 0 ? "belowBar" : "aboveBar",
      shape: e.move_pct > 0 ? "arrowUp" : "arrowDown",
      color: e.move_pct > 0 ? cssVar("--up") : cssVar("--down"),
      text: `${e.move_pct > 0 ? "+" : "-"}${Math.abs(e.move_pct).toFixed(2)}%`,
    }))
    .sort((a, b) => a.time - b.time);
  markers.setMarkers(mine);
  return mine.length;
}

/** Draw the markers and give the chart a text label for screen readers. */
function describeChart() {
  const count = renderMarkers();
  const marked = count ? `, with ${count} simulated headline${count > 1 ? "s" : ""} marked` : "";
  document
    .getElementById("chart")
    .setAttribute("aria-label", `${loadedTicker} simulated price chart for the last 24 hours${marked}`);
}

/** The ticker's name, sector, price and day change above the chart. */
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

/** Load a ticker's day of 1-minute history into the chart. */
async function loadHistory(ticker) {
  if (!ensureChart()) return;
  const res = await getJSON(`/api/history?tickers=${encodeURIComponent(ticker)}`);
  if (!res.ok || ticker !== state.selected) return;
  const points = res.data.history[ticker] || [];
  series.setData(points);
  lastTime = points.length ? points[points.length - 1].time : 0;
  loadedTicker = ticker;
  fitWithRoom();
  describeChart();
  window.requestAnimationFrame(placeTag);
}

/** Add or update the current minute from the latest price. */
function tick() {
  if (!series || loadedTicker !== state.selected || state.serverTime === null) return;
  const quote = state.quotes.get(state.selected);
  if (!quote) return;
  const minute = Math.max(lastTime, Math.floor(state.serverTime / 60) * 60);
  series.update({ time: minute, value: quote.price });
  lastTime = minute;
  window.requestAnimationFrame(placeTag);
}

/** Follow the selected ticker, live prices, new headlines and the theme. */
export function init() {
  on("selected", (ticker) => {
    renderHeader();
    loadHistory(ticker);
  });
  on("prices", () => {
    renderHeader();
    tick();
  });
  on("events", () => {
    if (series && loadedTicker) describeChart();
  });
  on("theme", restyle);
}
