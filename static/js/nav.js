// Navigation: the top-bar pages (Trade, Orders & alerts, Analytics, Help & support) on wider
// screens, the bottom tabs on a phone, and the right column's Order ticket / Copper tabs.

import { emit, phoneQuery } from "./state.js";

const PAGES = ["trade", "orders", "analytics", "help"];
// On a phone, each page lives in a bottom-tab view.
const PHONE_VIEW = { trade: "markets", orders: "portfolio", analytics: "analytics", help: "help" };
const PAGE_HEADING = {
  orders: "orders-heading",
  analytics: "analytics-heading",
  help: "help-heading",
};

/** Show one phone view and mark its bottom tab. */
export function setView(view) {
  document.body.dataset.view = view;
  const tab = view === "analytics" || view === "help" ? "more" : view;
  for (const button of document.querySelectorAll(".tabbar button")) {
    if (button.dataset.view === tab) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  emit("view", view);
}

/** Show one screen on wider layouts (and the matching view on a phone). */
function setPage(page, { focus = false } = {}) {
  if (!PAGES.includes(page)) page = "trade";
  document.body.dataset.page = page;
  for (const link of document.querySelectorAll(".main-nav a")) {
    if (link.dataset.page === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (phoneQuery.matches && (page !== "trade" || focus)) setView(PHONE_VIEW[page]);
  if (focus && PAGE_HEADING[page]) document.getElementById(PAGE_HEADING[page]).focus();
  emit("page", page);
}

/** Open the screen the address names (#orders, #analytics, ...). */
function fromHash(focus) {
  const page = window.location.hash.replace("#", "") || "trade";
  // Other anchors (such as the skip link's #main) aren't pages: stay where you are.
  if (PAGES.includes(page)) setPage(page, { focus });
}

/** Show the order ticket or Copper in the right column (remembered). */
export function showSideTab(name) {
  const side = document.querySelector(".side");
  side.dataset.tab = name;
  for (const tab of side.querySelectorAll('[role="tab"]')) {
    const selected = tab.getAttribute("aria-controls") === name;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
  }
  try {
    window.localStorage.setItem("copperline-side-tab", name);
  } catch {
    // not remembered
  }
}

/** The right column's tabs, with arrow-key movement, starting on the saved tab. */
function initSideTabs() {
  const tabs = [...document.querySelectorAll('.side-tabs [role="tab"]')];
  for (const tab of tabs) {
    tab.addEventListener("click", () => showSideTab(tab.getAttribute("aria-controls")));
    tab.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      const next = tabs[(tabs.indexOf(tab) + 1) % tabs.length];
      showSideTab(next.getAttribute("aria-controls"));
      next.focus();
    });
  }
  let saved = null;
  try {
    saved = window.localStorage.getItem("copperline-side-tab");
  } catch {
    saved = null;
  }
  showSideTab(saved === "ticket" ? "ticket" : "copper");
}

/** "Skip to the order ticket" and "Skip to Copper": straight to the box to type in, from any
 * screen, so a keyboard user doesn't tab through the whole watchlist first. */
function initSkipLinks() {
  for (const link of document.querySelectorAll("[data-skip]")) {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      // Back to the Trade screen without a hashchange (which would move focus to a heading).
      window.history.replaceState(null, "", "#trade");
      setPage("trade");
      if (link.dataset.skip === "ticket") {
        emit("open-ticket", {});
        return;
      }
      if (phoneQuery.matches) setView("copper");
      else showSideTab("copper");
      document.getElementById("copper-input").focus();
    });
  }
}

/** Wire the bottom tabs, the address, the right-column tabs and the skip links. */
export function init() {
  for (const button of document.querySelectorAll(".tabbar button")) {
    button.addEventListener("click", () => setView(button.dataset.view));
  }
  window.addEventListener("hashchange", () => fromHash(true));
  initSideTabs();
  initSkipLinks();
  fromHash(false);
}
