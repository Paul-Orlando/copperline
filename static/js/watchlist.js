// Watchlist: name, live price, day change, sparkline; search to add; remove.

import { deleteJSON, getJSON, postJSON } from "./api.js";
import { money, renderChange, signedPct } from "./format.js";
import { announce, emit, on, reducedMotion, state } from "./state.js";

const SVG = "http://www.w3.org/2000/svg";
const list = () => document.getElementById("watchlist");
const message = () => document.getElementById("watch-message");
const sparks = new Map(); // ticker -> [{time, value}]

/** The add form's message line. */
function setMessage(text, isError = false) {
  const el = message();
  el.textContent = text;
  el.classList.toggle("error", isError);
}

/** Every tradeable ticker as a suggestion for the add field. */
export function fillTickerOptions() {
  const options = document.getElementById("ticker-options");
  options.replaceChildren();
  for (const [ticker, name] of state.names) {
    if (state.watchlist.includes(ticker)) continue;
    const option = document.createElement("option");
    option.value = ticker;
    option.label = name;
    option.textContent = `${ticker} · ${name}`;
    options.append(option);
  }
}

/** A ticker or company name typed by the visitor, as a ticker. */
function resolveTicker(raw) {
  const text = raw.trim();
  if (!text) return "";
  const upper = text.split(/[\s·]/)[0].toUpperCase();
  if (state.names.has(upper)) return upper;
  // A company name, or any part of one, if it matches exactly one ticker ("Disney" → DIS).
  const lower = text.toLowerCase();
  const matches = [...state.names].filter(([, name]) => name.toLowerCase().includes(lower));
  return matches.length === 1 ? matches[0][0] : upper;
}

/** A small sparkline of the day's prices for a row. */
function sparkline(ticker) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 64 24");
  svg.setAttribute("class", "w-spark");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const line = document.createElementNS(SVG, "polyline");
  svg.append(line);
  drawSpark(line, ticker);
  return svg;
}

/** Draw a sparkline's line (scaled to fit; coloured by direction). */
function drawSpark(line, ticker) {
  const points = sparks.get(ticker);
  if (!points || points.length < 2) return;
  const values = points.map((p) => p.value);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = high - low || 1;
  const coords = values.map((v, i) => {
    const x = (i / (values.length - 1)) * 64;
    const y = 22 - ((v - low) / span) * 20;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  line.setAttribute("points", coords.join(" "));
  const dir = values[values.length - 1] >= values[0] ? "up" : "down";
  line.setAttribute("class", `spark ${dir}`);
}

/** One watchlist row: select, Trade (phone) and remove. */
function row(ticker) {
  const li = document.createElement("li");
  li.className = "watch-row";
  li.dataset.ticker = ticker;
  if (ticker === state.selected) li.classList.add("selected");

  const select = document.createElement("button");
  select.type = "button";
  select.className = "watch-select";
  select.setAttribute("aria-pressed", String(ticker === state.selected));
  const sym = document.createElement("span");
  sym.className = "w-sym";
  sym.textContent = ticker;
  const name = document.createElement("span");
  name.className = "w-name";
  name.textContent = state.names.get(ticker) || "";
  const price = document.createElement("span");
  price.className = "w-price num";
  const change = document.createElement("span");
  change.className = "w-change num";
  select.append(sym, name, sparkline(ticker), price, change);
  select.addEventListener("click", () => emit("select", { ticker, fromWatchlist: true }));

  const trade = document.createElement("button");
  trade.type = "button";
  trade.className = "watch-trade phone-only";
  trade.textContent = "Trade";
  trade.setAttribute("aria-label", `Trade ${ticker}`);
  trade.addEventListener("click", (event) => {
    emit("select", { ticker });
    emit("open-ticket", { side: "buy", opener: event.currentTarget });
  });

  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "watch-remove";
  remove.textContent = "×"; // shown on hover and keyboard focus; always on touch screens
  remove.setAttribute("aria-label", `Remove ${ticker} from watchlist`);
  remove.title = `Remove ${ticker} from watchlist`;
  remove.addEventListener("click", () => removeTicker(ticker));

  li.append(select, trade, remove);
  updateRow(li, false);
  return li;
}

/** Refresh a row's price and change, flashing it when the price moves. */
function updateRow(li, flash = true) {
  const quote = state.quotes.get(li.dataset.ticker);
  if (!quote) return;
  const priceEl = li.querySelector(".w-price");
  const before = priceEl.dataset.value ? Number(priceEl.dataset.value) : null;
  priceEl.textContent = money(quote.price);
  priceEl.dataset.value = String(quote.price);
  renderChange(li.querySelector(".w-change"), quote.change, [signedPct(quote.change_pct)]);
  // The row's own text is its name: ticker, company, price and the day's change (with up/down).
  if (flash && before !== null && before !== quote.price && !reducedMotion.matches) {
    priceEl.classList.remove("flash-up", "flash-down");
    void priceEl.offsetWidth; // restart the animation
    priceEl.classList.add(quote.price > before ? "flash-up" : "flash-down");
  }
}

/** Draw the whole watchlist (or its empty state). */
export function render() {
  const el = list();
  el.replaceChildren(...state.watchlist.map(row));
  document.getElementById("watch-empty").hidden = state.watchlist.length > 0;
  fillTickerOptions();
}

/** Fetch thinned day histories for the sparklines. */
export async function loadSparks() {
  if (!state.watchlist.length) return;
  const res = await getJSON(`/api/history?tickers=${state.watchlist.join(",")}&points=48`);
  if (!res.ok) return;
  for (const [ticker, points] of Object.entries(res.data.history)) sparks.set(ticker, points);
  for (const li of list().children) {
    const line = li.querySelector(".w-spark polyline");
    if (line) drawSpark(line, li.dataset.ticker);
  }
}

/** Fetch the watchlist and draw it. */
export async function load() {
  const res = await getJSON("/api/watchlist");
  if (!res.ok) return;
  setWatchlist(res.data.watchlist);
  await loadSparks();
}

/** Keep the watchlist in shared state and redraw it. */
function setWatchlist(quotes) {
  state.watchlist = quotes.map((q) => q.ticker);
  for (const q of quotes) state.quotes.set(q.ticker, q);
  render();
}

/** Add a ticker from the form. */
async function addTicker(raw) {
  const ticker = resolveTicker(raw);
  if (!ticker) {
    setMessage("Type a ticker or company name.", true);
    return;
  }
  const res = await postJSON("/api/watchlist", { ticker });
  if (!res.ok) {
    setMessage(res.error, true);
    announce(res.error, { urgent: true });
    return;
  }
  setWatchlist(res.data.watchlist);
  setMessage(res.data.message);
  announce(res.data.message);
  document.getElementById("watch-search").value = "";
  await loadSparks();
}

/** Remove a ticker, then move focus somewhere sensible. */
async function removeTicker(ticker) {
  const res = await deleteJSON(`/api/watchlist/${encodeURIComponent(ticker)}`);
  if (!res.ok) {
    setMessage(res.error, true);
    announce(res.error, { urgent: true });
    return;
  }
  setWatchlist(res.data.watchlist);
  setMessage(res.data.message);
  announce(res.data.message);
  document.getElementById("watch-search").focus();
}

/** Wire the add form and follow prices, selection and watchlist changes. */
export function init() {
  document.getElementById("watch-add").addEventListener("submit", (event) => {
    event.preventDefault();
    addTicker(document.getElementById("watch-search").value);
  });
  on("prices", () => {
    for (const li of list().children) updateRow(li);
  });
  on("selected", (ticker) => {
    for (const li of list().children) {
      const isSelected = li.dataset.ticker === ticker;
      li.classList.toggle("selected", isSelected);
      li.querySelector(".watch-select").setAttribute("aria-pressed", String(isSelected));
    }
  });
  on("reset", load);
  on("watchlist-changed", load); // a Copper watchlist card was approved
  window.setInterval(loadSparks, 60_000);
}
