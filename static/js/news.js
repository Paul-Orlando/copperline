// Market events: the news strip of simulated headlines. Every headline is fictional and
// labelled "Simulated headline". New events are fetched when the price stream says so.

import { getJSON } from "./api.js";
import { $ } from "./dom.js";
import { renderChange, timeOfDay } from "./format.js";
import { emit, on, state } from "./state.js";

const SHOWN = 8; // headlines in the strip
let lastId = null; // the newest event drawn (fetch again only when it changes)

/** The news strip: the latest simulated headlines, each labelled. */
function render(events) {
  const items = events.slice(0, SHOWN).map((e) => {
    const li = document.createElement("li");
    li.className = "news-item";
    const label = document.createElement("span");
    label.className = "news-label";
    label.textContent = e.label; // "Simulated headline"
    const ticker = document.createElement("button");
    ticker.type = "button";
    ticker.className = "link-button news-ticker";
    ticker.textContent = e.ticker;
    ticker.setAttribute("aria-label", `Show ${e.ticker}`);
    ticker.addEventListener("click", () => emit("select", { ticker: e.ticker }));
    const text = document.createElement("span");
    text.className = "news-text";
    text.textContent = e.headline;
    const move = document.createElement("span");
    move.className = "num";
    renderChange(move, e.move_pct, [`${Math.abs(e.move_pct).toFixed(2)}%`]);
    const time = document.createElement("time");
    time.className = "news-time";
    time.textContent = timeOfDay(new Date(e.time * 1000).toISOString());
    li.append(label, ticker, text, move, time);
    return li;
  });
  $("news-list").replaceChildren(...items);
  $("news-empty").hidden = items.length > 0;
}

/** Fetch today's events and draw them (the chart marks them too). */
export async function load() {
  const res = await getJSON("/api/events");
  if (!res.ok) return;
  lastId = res.data.last_event_id;
  state.events = res.data.events;
  render(res.data.events);
  emit("events", res.data.events);
}

/** Fetch again whenever the price stream reports a new event. */
export function init() {
  on("market-events", (id) => {
    if (id !== undefined && id !== lastId) load();
  });
}
