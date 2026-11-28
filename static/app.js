// Copperline trade screen. Plain ES modules, no build step.

import * as analytics from "./js/analytics.js";
import { getJSON } from "./js/api.js";
import * as chart from "./js/chart.js";
import * as copper from "./js/copper.js";
import * as dialogs from "./js/dialogs.js";
import * as help from "./js/help.js";
import * as nav from "./js/nav.js";
import * as news from "./js/news.js";
import * as orders from "./js/orders.js";
import * as portfolio from "./js/portfolio.js";
import { emit, on, phoneQuery, state } from "./js/state.js";
import * as theme from "./js/theme.js";
import * as ticket from "./js/ticket.js";
import { toast } from "./js/toast.js";
import * as tour from "./js/tour.js";
import * as watchlist from "./js/watchlist.js";

/** The phone's Buy and Sell buttons open the order ticket. */
function initTicketButtons() {
  for (const button of document.querySelectorAll("[data-open-ticket]")) {
    button.addEventListener("click", (event) =>
      emit("open-ticket", { side: button.dataset.openTicket, opener: event.currentTarget }),
    );
  }
}

/** Show a ticker everywhere (chart, ticket); on a phone, from the watchlist, go to Trade. */
function select({ ticker, fromWatchlist = false }) {
  if (!state.names.has(ticker)) return;
  state.selected = ticker;
  emit("selected", ticker);
  if (fromWatchlist && phoneQuery.matches) nav.setView("trade");
}

/** Store a price payload's quotes and tell every listener; it also says if there are new headlines. */
function applyPrices(payload) {
  state.serverTime = payload.time ?? state.serverTime;
  for (const quote of payload.prices) {
    state.quotes.set(quote.ticker, quote);
    state.names.set(quote.ticker, quote.name);
  }
  emit("prices");
  emit("market-events", payload.last_event_id);
}

/** This visitor's notifications: alerts triggered and orders filled or failed, sent once. */
function applyNotices(payload) {
  for (const notice of payload.notices) {
    const kind = notice.kind === "order_failed" ? "error" : notice.kind === "alert" ? "alert" : "ok";
    toast(notice.message, { kind, urgent: notice.kind === "order_failed" });
  }
  emit("notices", payload.notices);
}

/** Live prices and this visitor's notices over server-sent events. */
function connectStream() {
  const source = new EventSource("/api/stream/prices");
  source.addEventListener("prices", (event) => applyPrices(JSON.parse(event.data)));
  source.addEventListener("notices", (event) => applyNotices(JSON.parse(event.data)));
  // EventSource reconnects by itself after a dropped connection.
}

/** Start every part of the screen, then load the visitor's data and open the stream. */
async function boot() {
  theme.init();
  nav.init();
  initTicketButtons();
  dialogs.init();
  tour.init();
  watchlist.init();
  chart.init();
  portfolio.init();
  ticket.init();
  orders.init();
  news.init();
  copper.init();
  analytics.init();
  help.init();
  on("select", select);
  on("acknowledged", () => tour.startIfNew());

  // The first request creates this visitor's guest portfolio; the rest wait for its cookie.
  const me = await dialogs.loadMe();
  dialogs.showWelcomeIfNeeded(me);

  const prices = await getJSON("/api/prices");
  if (prices.ok) applyPrices(prices.data);
  await Promise.all([
    watchlist.load(),
    portfolio.loadPortfolio(),
    orders.loadAll(),
    news.load(),
    copper.load(),
  ]);
  // On a slow connection the watchlist can be used before everything above has loaded: keep a
  // ticker the visitor has already picked instead of switching the chart and ticket under them.
  if (!state.selected) select({ ticker: state.watchlist[0] || "AAPL" });
  // Opened straight on #analytics: the page was set before Analytics was listening.
  if (document.body.dataset.page === "analytics") analytics.load();
  if (document.body.dataset.page === "help") help.load();
  connectStream();
}

boot();
