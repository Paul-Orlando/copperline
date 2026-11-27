// Copperline trade screen. Plain ES modules, no build step.

import { getJSON } from "./js/api.js";
import * as chart from "./js/chart.js";
import * as copper from "./js/copper.js";
import * as dialogs from "./js/dialogs.js";
import * as portfolio from "./js/portfolio.js";
import { emit, on, phoneQuery, state } from "./js/state.js";
import * as ticket from "./js/ticket.js";
import * as watchlist from "./js/watchlist.js";

function setView(view) {
  document.body.dataset.view = view;
  for (const button of document.querySelectorAll(".tabbar button")) {
    if (button.dataset.view === view) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}

function initLayout() {
  for (const button of document.querySelectorAll(".tabbar button")) {
    button.addEventListener("click", () => setView(button.dataset.view));
  }
  for (const button of document.querySelectorAll("[data-open-ticket]")) {
    button.addEventListener("click", (event) =>
      emit("open-ticket", { side: button.dataset.openTicket, opener: event.currentTarget }),
    );
  }
}

function select({ ticker, fromWatchlist = false }) {
  if (!state.names.has(ticker)) return;
  state.selected = ticker;
  emit("selected", ticker);
  if (fromWatchlist && phoneQuery.matches) setView("trade");
}

function applyPrices(payload) {
  state.serverTime = payload.time ?? state.serverTime;
  for (const quote of payload.prices) {
    state.quotes.set(quote.ticker, quote);
    state.names.set(quote.ticker, quote.name);
  }
  emit("prices");
}

function connectStream() {
  const source = new EventSource("/api/stream/prices");
  source.addEventListener("prices", (event) => applyPrices(JSON.parse(event.data)));
  // EventSource reconnects by itself after a dropped connection.
}

async function boot() {
  initLayout();
  dialogs.init();
  watchlist.init();
  chart.init();
  portfolio.init();
  ticket.init();
  copper.init();
  on("select", select);

  // The first request creates this visitor's guest portfolio; the rest wait for its cookie.
  const me = await dialogs.loadMe();
  dialogs.showWelcomeIfNeeded(me);

  const prices = await getJSON("/api/prices");
  if (prices.ok) applyPrices(prices.data);
  await Promise.all([
    watchlist.load(),
    portfolio.loadPortfolio(),
    portfolio.loadHistory(),
    copper.load(),
  ]);
  select({ ticker: state.watchlist[0] || "AAPL" });
  connectStream();
}

boot();
