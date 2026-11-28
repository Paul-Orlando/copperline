// Top-bar totals, the phone summary and the Positions table. Every figure comes from the server's
// metrics module; this file only formats them.

import { getJSON } from "./api.js";
import { $, cell, el } from "./dom.js";
import { money, pct, renderChange, shares, signedMoney, signedPct } from "./format.js";
import { emit, on, state } from "./state.js";

const REFRESH_MS = 3000; // values follow the simulated prices

/** Total value and day change in the top bar, and the phone's three-figure summary. */
function renderTotals(p) {
  $("total-value").textContent = money(p.total_value);
  // A flat day shows "$0.00 (0.00%)": renderChange leaves out the sign and arrow at zero.
  renderChange($("day-change"), p.day_change, [
    signedMoney(p.day_change),
    `(${signedPct(p.day_change_pct)})`,
  ]);
  $("phone-total").textContent = money(p.total_value);
  $("phone-cash").textContent = money(p.cash);
  renderChange($("phone-pnl"), p.unrealized_pnl, [signedMoney(p.unrealized_pnl)]);
}

/** One row per position; the ticker is a button that shows its chart. */
function renderPositions(p) {
  const rows = p.positions.map((pos) => {
    const select = el("button", "link-button", pos.ticker);
    select.type = "button";
    select.setAttribute("aria-label", `Show ${pos.ticker}`);
    select.addEventListener("click", () => emit("select", { ticker: pos.ticker }));
    const pnl = el("span");
    renderChange(pnl, pos.unrealized_pnl, [
      signedMoney(pos.unrealized_pnl),
      `(${signedPct(pos.unrealized_pnl_pct)})`,
    ]);
    const tr = el("tr");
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

/** Keep the latest portfolio in shared state and redraw what shows it. */
export function setPortfolio(p) {
  state.portfolio = p;
  renderTotals(p);
  renderPositions(p);
}

/** Fetch the portfolio and tell every listener (ticket, analytics, ...). */
export async function loadPortfolio() {
  const res = await getJSON("/api/portfolio");
  if (res.ok) emit("portfolio", res.data);
}

/** Follow portfolio updates, resets and notices, and refresh every few seconds. */
export function init() {
  on("portfolio", setPortfolio);
  on("reset", loadPortfolio);
  on("notices", loadPortfolio); // an order filled or failed, or an alert triggered
  window.setInterval(() => {
    if (document.visibilityState === "visible") loadPortfolio();
  }, REFRESH_MS);
}
