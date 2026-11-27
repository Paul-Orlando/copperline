// Top-bar totals, Positions and History tabs.

import { getJSON } from "./api.js";
import { money, pct, renderChange, shares, signedMoney, signedPct, timeOfDay } from "./format.js";
import { emit, on, state } from "./state.js";

const $ = (id) => document.getElementById(id);

function cell(text, className = "") {
  const td = document.createElement("td");
  if (className) td.className = className;
  if (text instanceof Node) td.append(text);
  else td.textContent = text;
  return td;
}

function renderTotals(p) {
  $("total-value").textContent = money(p.total_value);
  // A new portfolio shows "$0.00 (0.00%)": no sign or arrow when the day change is zero.
  renderChange($("day-change"), p.day_change, [
    signedMoney(p.day_change),
    `(${signedPct(p.day_change_pct, p.day_change === 0 ? 2 : 1)})`,
  ]);
  $("phone-total").textContent = money(p.total_value);
  $("phone-cash").textContent = money(p.cash);
  renderChange($("phone-pnl"), p.unrealized_pnl, [signedMoney(p.unrealized_pnl)]);
}

function renderPositions(p) {
  const rows = p.positions.map((pos) => {
    const tr = document.createElement("tr");
    const select = document.createElement("button");
    select.type = "button";
    select.className = "link-button";
    select.textContent = pos.ticker;
    select.setAttribute("aria-label", `Show ${pos.ticker}`);
    select.addEventListener("click", () => emit("select", { ticker: pos.ticker }));
    const pnl = document.createElement("span");
    renderChange(pnl, pos.unrealized_pnl, [
      signedMoney(pos.unrealized_pnl),
      `(${signedPct(pos.unrealized_pnl_pct, 1)})`,
    ]);
    tr.append(
      cell(select),
      cell(shares(pos.quantity), "r num"),
      cell(money(pos.avg_cost), "r num wide-only"),
      cell(money(pos.price), "r num wide-only"),
      cell(money(pos.value), "r num"),
      cell(pnl, "r num"),
      cell(pct(pos.weight_pct), "r num wide-only"),
    );
    return tr;
  });
  $("positions-body").replaceChildren(...rows);
  $("positions-table").hidden = rows.length === 0;
  $("positions-empty").hidden = rows.length > 0;
}

export function setPortfolio(p) {
  state.portfolio = p;
  renderTotals(p);
  renderPositions(p);
}

export async function loadPortfolio() {
  const res = await getJSON("/api/portfolio");
  if (res.ok) emit("portfolio", res.data);
}

export async function loadHistory() {
  const res = await getJSON("/api/orders");
  if (!res.ok) return;
  const rows = res.data.orders.map((o) => {
    const tr = document.createElement("tr");
    const label = `${o.side === "buy" ? "Buy" : "Sell"} ${o.ticker}`;
    tr.append(
      cell(timeOfDay(o.time)),
      cell(label),
      cell(shares(o.quantity), "r num"),
      cell(money(o.price), "r num wide-only"),
      cell(money(o.total), "r num"),
    );
    return tr;
  });
  $("history-body").replaceChildren(...rows);
  $("history-table").hidden = rows.length === 0;
  $("history-empty").hidden = rows.length > 0;
}

function initTabs() {
  const tabs = [...document.querySelectorAll('.portfolio-panel [role="tab"]')];
  const activate = (tab, focus = false) => {
    for (const t of tabs) {
      const selected = t === tab;
      t.setAttribute("aria-selected", String(selected));
      t.tabIndex = selected ? 0 : -1;
      $(t.getAttribute("aria-controls")).hidden = !selected;
    }
    if (focus) tab.focus();
  };
  for (const tab of tabs) {
    tab.addEventListener("click", () => activate(tab));
    tab.addEventListener("keydown", (event) => {
      const i = tabs.indexOf(tab);
      if (event.key === "ArrowRight") activate(tabs[(i + 1) % tabs.length], true);
      if (event.key === "ArrowLeft") activate(tabs[(i - 1 + tabs.length) % tabs.length], true);
    });
  }
}

export function init() {
  initTabs();
  on("portfolio", setPortfolio);
  on("filled", loadHistory);
  on("reset", () => {
    loadPortfolio();
    loadHistory();
  });
  // Values follow live prices; the server computes every figure.
  window.setInterval(() => {
    if (document.visibilityState === "visible") loadPortfolio();
  }, 3000);
}
