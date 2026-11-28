// The first-visit tour: three short steps (watchlist, order ticket, Copper) after the "Before
// you start" card, with Skip. It can be replayed from the top bar (or More, on a phone).

import { $ } from "./dom.js";
import { setView, showSideTab } from "./nav.js";
import { phoneQuery, reducedMotion } from "./state.js";

const KEY = "copperline-tour-done";
const STEPS = [
  {
    title: "Watchlist",
    body: "Pick a stock here to see its simulated price chart. Add or remove tickers at the top.",
    target: "#markets",
    view: "markets",
  },
  {
    title: "Order ticket",
    body: "Buy or sell by shares or dollars, as a market, limit, stop or stop-limit order. Risk checks every order before it fills.",
    target: "#ticket",
    phoneTarget: ".trade-buttons",
    view: "trade",
    side: "ticket",
  },
  {
    title: "Copper",
    body: "Ask Copper about your portfolio or for a trade. It sets up order cards, and nothing changes until you approve one.",
    target: "#copper",
    view: "copper",
    side: "copper",
  },
];
let index = 0; // the step showing
let opener = null; // the Tour button that started it (focus returns there)
let highlighted = null; // the element outlined for the current step

/** True once this browser has finished or skipped the tour. */
function done() {
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

/** Position the tour dialog beside its target, inside the window. */
function place(dialog, target) {
  dialog.style.margin = "0";
  const box = target.getBoundingClientRect();
  const width = dialog.offsetWidth;
  const height = dialog.offsetHeight;
  const gap = 14;
  let left = box.right + gap;
  if (left + width > window.innerWidth - 8) left = box.left - width - gap;
  if (left < 8) left = Math.max(8, Math.min(window.innerWidth - width - 8, box.left));
  let top = Math.max(8, Math.min(box.top, window.innerHeight - height - 8));
  if (phoneQuery.matches) {
    left = Math.max(8, (window.innerWidth - width) / 2);
    top = box.bottom + gap + height < window.innerHeight ? box.bottom + gap : 8;
  }
  dialog.style.left = `${Math.round(left)}px`;
  dialog.style.top = `${Math.round(top)}px`;
}

/** Show the current step: switch view or tab, highlight the target, update the dialog. */
function show() {
  const step = STEPS[index];
  if (phoneQuery.matches) setView(step.view);
  else if (step.side) showSideTab(step.side);
  if (!phoneQuery.matches && document.body.dataset.page !== "trade") window.location.hash = "#trade";
  if (highlighted) highlighted.classList.remove("tour-target");
  const target = document.querySelector(phoneQuery.matches && step.phoneTarget ? step.phoneTarget : step.target);
  highlighted = target;
  target.classList.add("tour-target");
  target.scrollIntoView({ block: "nearest", behavior: reducedMotion.matches ? "auto" : "smooth" });
  $("tour-step").textContent = `Step ${index + 1} of ${STEPS.length}`;
  $("tour-heading").textContent = step.title;
  $("tour-body").textContent = step.body;
  $("tour-back").hidden = index === 0;
  $("tour-next").textContent = index === STEPS.length - 1 ? "Done" : "Next";
  const dialog = $("tour");
  if (!dialog.open) dialog.showModal();
  place(dialog, target);
  $("tour-next").focus();
}

/** Remember the tour as done and close it. */
function finish() {
  try {
    window.localStorage.setItem(KEY, "1");
  } catch {
    // remembered for this page only
  }
  if ($("tour").open) $("tour").close();
}

/** Start the tour at step one (from the first-visit card or the Tour button). */
export function start(from = null) {
  opener = from;
  index = 0;
  show();
}

/** After the first-visit card: the tour, once per browser. */
export function startIfNew() {
  if (!done()) start(null);
}

/** Wire the tour's buttons, Escape, focus return and resizing. */
export function init() {
  for (const button of document.querySelectorAll(".tour-open")) {
    button.addEventListener("click", (event) => start(event.currentTarget));
  }
  $("tour-next").addEventListener("click", () => {
    if (index === STEPS.length - 1) finish();
    else {
      index += 1;
      show();
    }
  });
  $("tour-back").addEventListener("click", () => {
    index = Math.max(0, index - 1);
    show();
  });
  $("tour-skip").addEventListener("click", finish);
  $("tour").addEventListener("cancel", (event) => {
    event.preventDefault(); // Escape skips the tour, like the Skip button
    finish();
  });
  $("tour").addEventListener("close", () => {
    if (highlighted) highlighted.classList.remove("tour-target");
    highlighted = null;
    if (phoneQuery.matches) setView("markets");
    const back = opener && document.contains(opener) && opener.offsetParent !== null ? opener : $("main");
    back.focus();
  });
  window.addEventListener("resize", () => {
    if ($("tour").open && highlighted) place($("tour"), highlighted);
  });
}
