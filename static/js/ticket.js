// Order ticket: buy or sell, by shares or dollars, as a market, limit, stop or stop-limit order.
// The estimate and Risk messages come from the server's preview, which runs the same checks as
// a real order (for limit and stop orders, at their trigger price).

import { postJSON } from "./api.js";
import { money, shares } from "./format.js";
import { showSideTab } from "./nav.js";
import { announce, emit, on, phoneQuery, state } from "./state.js";

const $ = (id) => document.getElementById(id);
let previewTimer = null;
let previewSeq = 0;
let opener = null;

function side() {
  return document.querySelector('input[name="side"]:checked').value;
}

function mode() {
  return document.querySelector('input[name="mode"]:checked').value;
}

function orderType() {
  return $("ticket-type").value;
}

const TYPE_HELP = {
  market: "Market order at the current simulated price. Fractional shares to 4 decimal places.",
  limit: "A limit order waits until the price reaches your limit or better, then fills at your limit.",
  stop: "A stop order waits until the price reaches your stop, then fills at the stop price.",
  stop_limit:
    "When the price reaches your stop, it fills at the stop if that's within your limit; otherwise it waits as a limit order.",
};

const NUMBER = /^\d*\.?\d+$/;

function priceField(id) {
  const raw = $(id).value.trim().replace(/[$,\s]/g, "");
  if (!raw) return { empty: true };
  if (!NUMBER.test(raw)) return { invalid: true };
  return { value: Number(raw) };
}

function setMessage(text, kind = "") {
  const el = $("ticket-message");
  el.textContent = text;
  el.classList.remove("error", "ok");
  if (kind) el.classList.add(kind);
}

function body() {
  const raw = $("ticket-qty").value.trim().replace(/[$,\s]/g, "");
  if (!raw) return { empty: true };
  if (!/^-?\d*\.?\d+$/.test(raw)) return { invalid: true };
  const order = { ticker: state.selected, side: side(), order_type: orderType() };
  if (mode() === "shares") order.shares = Number(raw);
  else order.amount = Number(raw);
  const needs = [];
  if (order.order_type === "stop" || order.order_type === "stop_limit") needs.push(["ticket-stop", "stop_price", "stop price"]);
  if (order.order_type === "limit" || order.order_type === "stop_limit") needs.push(["ticket-limit", "limit_price", "limit price"]);
  for (const [id, key, label] of needs) {
    const price = priceField(id);
    if (price.empty) return { missingPrice: label, field: id };
    if (price.invalid) return { badPrice: label, field: id };
    order[key] = price.value;
  }
  return order;
}

function problem(order) {
  if (order.invalid) return ["Enter a number, such as 2 or 0.5.", "ticket-qty"];
  if (order.missingPrice) return [`Enter a ${order.missingPrice}.`, order.field];
  if (order.badPrice) return [`Enter the ${order.badPrice} as a number, such as 180 or 180.50.`, order.field];
  return null;
}

function renderStatic() {
  const ticker = state.selected || "";
  const verb = side() === "buy" ? "Buy" : "Sell";
  $("ticket-symbol").textContent = ticker;
  $("ticket-submit").textContent = ticker ? `${verb} ${ticker}` : verb;
  $("ticket-qty-label").textContent = mode() === "shares" ? "Shares" : "Dollar amount";
  $("ticket-qty").placeholder = mode() === "shares" ? "0" : "$0.00";
  $("ticket-estimate-label").textContent = side() === "buy" ? "Estimated cost" : "Estimated proceeds";
  const type = orderType();
  $("ticket-stop-field").hidden = !(type === "stop" || type === "stop_limit");
  $("ticket-limit-field").hidden = !(type === "limit" || type === "stop_limit");
  $("ticket-type-help").textContent = TYPE_HELP[type];
  $("ticket").dataset.type = type;
  const quote = state.quotes.get(ticker);
  $("ticket-price").textContent = quote ? money(quote.price) : "—";
  const p = state.portfolio;
  $("ticket-cash").textContent = p ? money(p.cash) : "—";
  const held = p && p.positions.find((pos) => pos.ticker === ticker);
  $("ticket-held").textContent = held ? `${shares(held.quantity)} shares` : "None";
}

function schedulePreview() {
  window.clearTimeout(previewTimer);
  previewTimer = window.setTimeout(preview, 250);
}

async function preview() {
  const order = body();
  if (order.empty) {
    $("ticket-estimate").textContent = "—";
    setMessage("");
    return;
  }
  const issue = problem(order);
  if (issue) {
    $("ticket-estimate").textContent = "—";
    // A missing price isn't an error yet while the visitor is still filling the form in.
    setMessage(order.missingPrice ? "" : issue[0], order.missingPrice ? "" : "error");
    return;
  }
  const seq = ++previewSeq;
  const res = await postJSON("/api/orders/preview", order);
  if (seq !== previewSeq) return; // a newer preview is on its way
  if (!res.ok) {
    setMessage(res.error, "error");
    return;
  }
  const data = res.data;
  if (data.quantity !== undefined) {
    $("ticket-estimate").textContent = `${money(data.estimated_total)} for ${shares(data.quantity)} shares`;
  } else {
    $("ticket-estimate").textContent = "—";
  }
  setMessage(data.ok ? "" : data.reason, data.ok ? "" : "error");
}

async function submit(event) {
  event.preventDefault();
  const order = body();
  if (order.empty) {
    setMessage(`Enter how many ${mode() === "shares" ? "shares" : "dollars"} to ${side()}.`, "error");
    $("ticket-qty").focus();
    return;
  }
  const issue = problem(order);
  if (issue) {
    setMessage(issue[0], "error");
    $(issue[1]).focus();
    return;
  }
  const button = $("ticket-submit");
  button.disabled = true;
  const res = await postJSON("/api/orders", order);
  button.disabled = false;

  if (!res.ok) {
    setMessage(res.error, "error");
    announce(`Order not placed. ${res.error}`, { urgent: true });
    return;
  }
  if (res.data.status === "open") {
    setMessage(res.data.message, "ok");
    announce(res.data.message);
    $("ticket-qty").value = "";
    $("ticket-estimate").textContent = "—";
    emit("orders-changed");
    return;
  }
  const fill = res.data.order;
  const verb = fill.side === "buy" ? "Bought" : "Sold";
  const text =
    `${verb} ${shares(fill.quantity)} ${fill.ticker} at ${money(fill.price)} ` +
    `(${money(fill.total)}). Cash is now ${money(res.data.portfolio.cash)}.`;
  setMessage(text, "ok");
  announce(text);
  $("ticket-qty").value = "";
  $("ticket-estimate").textContent = "—";
  emit("portfolio", res.data.portfolio);
  emit("filled", fill);
}

export function openTicket({ side: wanted, quantity, orderType: type, limitPrice, stopPrice, opener: from } = {}) {
  if (wanted) document.getElementById(wanted === "sell" ? "side-sell" : "side-buy").checked = true;
  if (type) {
    $("ticket-type").value = type;
    $("ticket-limit").value = limitPrice ? String(limitPrice) : "";
    $("ticket-stop").value = stopPrice ? String(stopPrice) : "";
  }
  if (quantity !== undefined) {
    // Pre-filled from a Copper order card (Edit): always by shares, as the card shows.
    document.getElementById("mode-shares").checked = true;
    $("ticket-qty").value = shares(quantity).replace(/,/g, "");
    setMessage("");
  }
  renderStatic();
  schedulePreview();
  if (!phoneQuery.matches) showSideTab("ticket");
  if (phoneQuery.matches) {
    opener = from || document.activeElement;
    document.body.classList.add("sheet-open");
    $("sheet-backdrop").hidden = false;
  }
  $("ticket-qty").focus();
}

export function closeTicket() {
  if (!document.body.classList.contains("sheet-open")) return;
  document.body.classList.remove("sheet-open");
  $("sheet-backdrop").hidden = true;
  if (opener && document.contains(opener)) opener.focus();
  opener = null;
}

export function init() {
  $("ticket-form").addEventListener("submit", submit);
  $("ticket-qty").addEventListener("input", schedulePreview);
  $("ticket-limit").addEventListener("input", schedulePreview);
  $("ticket-stop").addEventListener("input", schedulePreview);
  $("ticket-type").addEventListener("change", () => {
    renderStatic();
    schedulePreview();
  });
  for (const input of document.querySelectorAll('#ticket-form input[type="radio"]')) {
    input.addEventListener("change", () => {
      renderStatic();
      schedulePreview();
    });
  }
  $("ticket-close").addEventListener("click", closeTicket);
  $("sheet-backdrop").addEventListener("click", closeTicket);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeTicket();
  });
  phoneQuery.addEventListener("change", closeTicket);

  on("selected", () => {
    setMessage("");
    renderStatic();
    schedulePreview();
  });
  on("prices", renderStatic);
  on("portfolio", renderStatic);
  on("open-ticket", openTicket);
}
