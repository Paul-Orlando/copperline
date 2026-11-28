// Orders & alerts: open orders (with Cancel), price alerts (add and delete) and the order
// history. Every figure comes from the server; text is set with textContent only.

import { deleteJSON, getJSON, postJSON } from "./api.js";
import { $, cell } from "./dom.js";
import { money, shares, timeOfDay } from "./format.js";
import { announce, on, state } from "./state.js";

const TYPE_NAMES = { market: "Market", limit: "Limit", stop: "Stop", stop_limit: "Stop-limit" };
const STATUS_NAMES = {
  filled: "Filled",
  cancelled: "Cancelled",
  failed: "Failed",
  rejected: "Rejected",
};

/** "Buy AAPL" or "Sell AAPL". */
function orderLabel(o) {
  return `${o.side === "buy" ? "Buy" : "Sell"} ${o.ticker}`;
}

/** The trigger price(s) of an open order, e.g. "$180.00" or "stop $260.00, limit $262.00". */
function triggerText(o) {
  if (o.type === "limit") return money(o.limit_price);
  if (o.type === "stop") return money(o.stop_price);
  return `stop ${money(o.stop_price)}, limit ${money(o.limit_price)}`;
}

/** The open-orders table, each row with Cancel, and the count in the nav. */
function renderOpen(list) {
  const rows = list.map((o) => {
    const tr = document.createElement("tr");
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "btn btn-quiet btn-small";
    cancel.textContent = "Cancel";
    cancel.setAttribute("aria-label", `Cancel order: ${o.description}`);
    cancel.addEventListener("click", () => cancelOrder(o, cancel));
    const type = TYPE_NAMES[o.type] + (o.triggered ? " (stop reached)" : "");
    tr.append(
      cell(orderLabel(o)),
      cell(type),
      cell(shares(o.quantity), "r num"),
      cell(triggerText(o), "r num"),
      cell(timeOfDay(o.time), "wide-only"),
      cell(cancel, "r"),
    );
    tr.title = o.description;
    return tr;
  });
  $("open-orders-body").replaceChildren(...rows);
  $("open-orders-table").hidden = rows.length === 0;
  $("open-orders-empty").hidden = rows.length > 0;
  $("orders-count").textContent = list.length ? `(${list.length})` : "";
}

/** The alerts list, each with Delete. */
function renderAlerts(list) {
  const items = list.map((a) => {
    const li = document.createElement("li");
    li.className = `alert-item ${a.status}`;
    const text = document.createElement("span");
    const when = `${a.ticker} ${a.condition} ${money(a.price)}`;
    text.textContent =
      a.status === "triggered"
        ? `${when}: triggered at ${money(a.triggered_price)}`
        : `${when}: waiting`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "btn btn-quiet btn-small";
    remove.textContent = "Delete";
    remove.setAttribute("aria-label", `Delete alert: ${when}`);
    remove.addEventListener("click", () => deleteAlert(a, remove));
    li.append(text, remove);
    return li;
  });
  $("alerts-list").replaceChildren(...items);
  $("alerts-empty").hidden = items.length > 0;
}

/** Every order that isn't open, with the reason for failed and rejected ones. */
function renderHistory(list) {
  const rows = list.map((o) => {
    const tr = document.createElement("tr");
    const type = o.type === "market" ? "" : ` (${TYPE_NAMES[o.type].toLowerCase()})`;
    const status = cell(STATUS_NAMES[o.status] || o.status, `status-${o.status}`);
    if (o.reason && o.status !== "filled") status.title = o.reason;
    tr.append(
      cell(timeOfDay(o.updated_at)),
      cell(orderLabel(o) + type),
      status,
      cell(o.quantity === null ? "—" : shares(o.quantity), "r num"),
      cell(o.price === null ? "—" : money(o.price), "r num wide-only"),
      cell(o.total === null ? "—" : money(o.total), "r num"),
    );
    if (o.reason && o.status !== "filled") {
      // The reason is shown, not only in a tooltip: failed and rejected orders say why.
      const why = document.createElement("tr");
      why.className = "reason-row";
      const td = cell(o.reason);
      td.colSpan = 6;
      why.append(td);
      return [tr, why];
    }
    return [tr];
  });
  $("history-body").replaceChildren(...rows.flat());
  $("history-table").hidden = rows.length === 0;
  $("history-empty").hidden = rows.length > 0;
}

/** Fetch and draw the open orders. */
export async function loadOpen() {
  const res = await getJSON("/api/orders/open");
  if (res.ok) renderOpen(res.data.orders);
}

/** Fetch and draw the alerts. */
export async function loadAlerts() {
  const res = await getJSON("/api/alerts");
  if (res.ok) renderAlerts(res.data.alerts);
}

/** Fetch and draw the order history. */
export async function loadHistory() {
  const res = await getJSON("/api/orders/history");
  if (res.ok) renderHistory(res.data.orders);
}

/** Fetch and draw open orders, alerts and history. */
export function loadAll() {
  return Promise.all([loadOpen(), loadAlerts(), loadHistory()]);
}

/** Cancel an open order, then move focus to the open-orders heading. */
async function cancelOrder(order, button) {
  button.disabled = true;
  const res = await deleteJSON(`/api/orders/${order.id}`);
  if (!res.ok) {
    button.disabled = false;
    announce(res.error, { urgent: true });
    loadAll();
    return;
  }
  announce(res.data.message);
  await loadAll();
  $("open-orders-heading").focus();
}

/** Delete an alert, then move focus to the alerts heading. */
async function deleteAlert(alert, button) {
  button.disabled = true;
  const res = await deleteJSON(`/api/alerts/${alert.id}`);
  if (!res.ok) {
    button.disabled = false;
    announce(res.error, { urgent: true });
    return;
  }
  announce("Alert deleted.");
  await loadAlerts();
  $("alerts-heading").focus();
}

/** The alert form's message line. */
function setAlertMessage(text, kind = "") {
  const el = $("alert-message");
  el.textContent = text;
  el.classList.toggle("error", kind === "error");
}

/** Set an alert from the form (ticker and a numeric price are required). */
async function addAlert(event) {
  event.preventDefault();
  const ticker = $("alert-ticker").value.trim() || state.selected || "";
  const raw = $("alert-price").value.trim().replace(/[$,\s]/g, "");
  if (!ticker) {
    setAlertMessage("Enter a ticker, such as TSLA.", "error");
    $("alert-ticker").focus();
    return;
  }
  if (!/^\d*\.?\d+$/.test(raw)) {
    setAlertMessage("Enter the alert price as a number, such as 260.", "error");
    $("alert-price").focus();
    return;
  }
  const res = await postJSON("/api/alerts", {
    ticker,
    condition: $("alert-condition").value,
    price: Number(raw),
  });
  if (!res.ok) {
    setAlertMessage(res.error, "error");
    announce(res.error, { urgent: true });
    return;
  }
  setAlertMessage(res.data.message);
  announce(res.data.message);
  $("alert-price").value = "";
  loadAlerts();
}

/** Wire the alert form and reload when orders, fills or notices change. */
export function init() {
  $("alert-form").addEventListener("submit", addAlert);
  for (const id of ["open-orders-heading", "alerts-heading"]) $(id).tabIndex = -1;
  on("selected", (ticker) => {
    $("alert-ticker").placeholder = ticker;
  });
  on("orders-changed", loadAll);
  on("filled", loadHistory);
  on("notices", loadAll);
  on("reset", loadAll);
}
