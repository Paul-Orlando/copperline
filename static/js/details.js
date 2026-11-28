// The shared "Why did ... do that?" dialog: the audit of one Copper or Support reply, in plain
// sections from the server, plus the raw data the agent was given. Focus returns to the button
// that opened it.

import { getJSON } from "./api.js";
import { $, el } from "./dom.js";

/**
 * Open the dialog for one reply.
 * @param {string} url              the details endpoint, e.g. /api/copper/turns/3/details
 * @param {string} title            "Why did Copper do that?" or "Why did Support do that?"
 * @param {HTMLElement} opener      the Details button (focus goes back to it on close)
 * @param {string} [rawLabel]       label for the raw data, or "" to leave it out
 */
export async function showDetails(url, title, opener, rawLabel = "") {
  const dialog = $("details-dialog");
  const body = $("details-body");
  $("details-heading").textContent = title;
  body.replaceChildren(el("p", "muted", "Loading…"));
  dialog.showModal();
  $("details-close").focus();
  dialog.addEventListener("close", () => opener.focus(), { once: true });

  const res = await getJSON(url);
  if (!res.ok) {
    body.replaceChildren(el("p", "error", res.error));
    return;
  }
  const d = res.data;
  const parts = [el("p", "details-q", `You asked: “${d.message}”`)];
  for (const section of d.sections) {
    parts.push(el("h3", "", section.title));
    const list = el("ul");
    for (const item of section.items) list.append(el("li", "", item));
    parts.push(list);
  }
  if (rawLabel && d.data) {
    const raw = el("details", "details-raw");
    raw.append(el("summary", "", rawLabel));
    const pre = el("pre", "", JSON.stringify(d.data, null, 2));
    // It scrolls, so it takes keyboard focus (arrow keys scroll it).
    pre.tabIndex = 0;
    pre.setAttribute("role", "region");
    pre.setAttribute("aria-label", "The data the assistant was given");
    raw.append(pre);
    parts.push(raw);
  }
  body.replaceChildren(...parts);
}
