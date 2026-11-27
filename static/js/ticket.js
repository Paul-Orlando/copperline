// Order ticket: buy or sell, by shares or dollars. The estimate and Risk messages come from
// the server's preview, which runs the same checks as a real order.

import { postJSON } from "./api.js";
import { money, shares } from "./format.js";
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
  const order = { ticker: state.selected, side: side() };
  if (mode() === "shares") order.shares = Number(raw);
  else order.amount = Number(raw);
  return order;
}

function renderStatic() {
  const ticker = state.selected || "";
  const verb = side() === "buy" ? "Buy" : "Sell";
  $("ticket-symbol").textContent = ticker;
  $("ticket-submit").textContent = ticker ? `${verb} ${ticker}` : verb;
  $("ticket-qty-label").textContent = mode() === "shares" ? "Shares" : "Dollar amount";
  $("ticket-qty").placeholder = mode() === "shares" ? "0" : "$0.00";
  $("ticket-estimate-label").textContent = side() === "buy" ? "Estimated cost" : "Estimated proceeds";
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
  if (order.invalid) {
    $("ticket-estimate").textContent = "—";
    setMessage("Enter a number, such as 2 or 0.5.", "error");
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
  if (order.invalid) {
    setMessage("Enter a number, such as 2 or 0.5.", "error");
    $("ticket-qty").focus();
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

export function openTicket({ side: wanted, quantity, opener: from } = {}) {
  if (wanted) document.getElementById(wanted === "sell" ? "side-sell" : "side-buy").checked = true;
  if (quantity !== undefined) {
    // Pre-filled from a Copper order card (Edit): always by shares, as the card shows.
    document.getElementById("mode-shares").checked = true;
    $("ticket-qty").value = shares(quantity).replace(/,/g, "");
    setMessage("");
  }
  renderStatic();
  schedulePreview();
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
