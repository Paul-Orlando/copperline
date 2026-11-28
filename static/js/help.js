// Help & support: contact card, team, articles, system status, support cases, callbacks and the
// Copperline Support chat (with "Why did Support do that?"). Text is set with textContent only.

import { getJSON, postJSON } from "./api.js";
import { showDetails } from "./details.js";
import { $, el } from "./dom.js";
import { timeOfDay } from "./format.js";
import { renderLimitNote } from "./limits.js";
import { announce, on } from "./state.js";

let loaded = false; // the static content (contact, team, articles) is drawn once
let sending = false; // one chat message at a time

/** True while the Help screen is showing (desktop page or phone view). */
function visible() {
  return document.body.dataset.page === "help" || document.body.dataset.view === "help";
}

// --- static content -----------------------------------------------------------------------------

/** The (fictional) contact card, with phone and email links. */
function renderContact(c) {
  const rows = [
    ["Client support", c.support_phone, `tel:+1${c.support_phone.replace(/\D/g, "")}`],
    ["Hours", c.support_hours],
    ["Email", c.support_email, `mailto:${c.support_email}`],
    ["Main line", c.main_line, `tel:+1${c.main_line.replace(/\D/g, "")}`],
    ["Address", `${c.company} (fictional), ${c.address}`],
  ];
  $("contact-list").replaceChildren(
    ...rows.map(([label, value, href]) => {
      const div = el("div");
      const dd = el("dd");
      if (href) {
        const a = el("a", "", value);
        a.href = href;
        dd.append(a);
      } else {
        dd.textContent = value;
      }
      div.append(el("dt", "", label), dd);
      return div;
    }),
  );
}

/** The four (fictional) support staff and what each handles. */
function renderTeam(team) {
  $("team-list").replaceChildren(
    ...team.map((m) => {
      const li = el("li", "team-card");
      const initials = el("span", "team-initials", m.name.split(" ").map((p) => p[0]).join(""));
      initials.setAttribute("aria-hidden", "true");
      const text = el("div");
      text.append(el("strong", "", m.name), el("span", "team-role", m.role), el("span", "team-handles", m.handles));
      li.append(initials, text);
      return li;
    }),
  );
}

/** The help articles as expandable sections. */
function renderArticles(articles) {
  $("articles-list").replaceChildren(
    ...articles.map((a) => {
      const details = el("details", "article");
      details.id = `article-${a.id}`;
      details.append(el("summary", "", a.title), ...a.body.map((p) => el("p", "", p)));
      return details;
    }),
  );
}

/** The topic choices for cases and callbacks. */
function fillTopics(topics) {
  for (const id of ["case-topic", "callback-topic"]) {
    const select = $(id);
    select.replaceChildren(...topics.map((t) => el("option", "", t)));
  }
}

// --- status ---------------------------------------------------------------------------------------

const STATUS_WORDS = { operational: "Operational", degraded: "Degraded", down: "Down" };

/** System status from the server's live checks. */
async function loadStatus() {
  const res = await getJSON("/api/support/status");
  if (!res.ok) return;
  const rows = [
    ["Price feed", res.data.price_feed],
    ["Copper", res.data.copper],
    ["Copperline Support", res.data.support],
  ];
  $("status-list").replaceChildren(
    ...rows.map(([name, s]) => {
      const li = el("li", `status-item status-${s.status}`);
      const dot = el("span", "status-dot");
      dot.setAttribute("aria-hidden", "true");
      const label = el("span", "status-name", name);
      const word = el("strong", "status-word", STATUS_WORDS[s.status]);
      li.append(dot, label, word, el("span", "status-detail small muted", s.detail));
      return li;
    }),
  );
  $("status-checked").textContent = res.data.checked_at
    ? `Checked at ${timeOfDay(res.data.checked_at)} from live checks.`
    : "";
}

// --- cases and callbacks --------------------------------------------------------------------------

/** The visitor's cases with status, routed team member and any simulated reply. */
function renderCases(cases) {
  $("cases-list").replaceChildren(
    ...cases.map((c) => {
      const li = el("li", `case-item case-${c.status}`);
      const head = el("div", "case-head");
      head.append(
        el("strong", "case-ref", c.reference),
        el("span", `case-status status-${c.status}`, c.status_label),
        el("span", "small muted", `${c.topic} · ${c.team_member}`),
      );
      li.append(head, el("p", "case-text", c.description));
      if (c.reply) {
        const reply = el("div", "case-reply");
        reply.append(el("span", "case-label", c.reply_label), el("p", "", c.reply));
        li.append(reply);
      } else if (c.status === "open") {
        li.append(el("p", "small muted", `Waiting for a (simulated) reply from ${c.team_member}.`));
      }
      if (c.status !== "closed") {
        const close = el("button", "btn btn-quiet btn-small", "Close case");
        close.type = "button";
        close.setAttribute("aria-label", `Close case ${c.reference}`);
        close.addEventListener("click", () => closeCase(c, close));
        li.append(close);
      }
      return li;
    }),
  );
  $("cases-empty").hidden = cases.length > 0;
}

/** The visitor's callback requests. */
function renderCallbacks(callbacks) {
  $("callbacks-list").replaceChildren(
    ...callbacks.map((c) => {
      const li = el("li", "case-item");
      const head = el("div", "case-head");
      head.append(
        el("strong", "case-ref", c.reference),
        el("span", "case-status status-open", c.status_label),
        el("span", "small muted", `${c.topic} · ${c.team_member}`),
      );
      li.append(head, el("p", "case-text", `${c.name}, ${c.preferred_time}. ${c.note}`));
      return li;
    }),
  );
}

/** Fetch cases and callbacks together. */
async function loadCases() {
  const [cases, callbacks] = await Promise.all([getJSON("/api/support/cases"), getJSON("/api/support/callbacks")]);
  if (cases.ok) renderCases(cases.data.cases);
  if (callbacks.ok) renderCallbacks(callbacks.data.callbacks);
}

/** A form's message line, marked as an error when it is one. */
function formMessage(id, text, error = false) {
  const p = $(id);
  p.textContent = text;
  p.classList.toggle("error", error);
}

/** On a slow connection a form can be sent before the screen's data (with the topic list) has
 * arrived: wait for it, so the case or callback goes out with the default topic shown. */
async function topicsReady() {
  if (!loaded) await load();
}

/** Open a case from the form (a description is required). */
async function openCase(event) {
  event.preventDefault();
  const description = $("case-description").value.trim();
  if (!description) {
    formMessage("case-message", "Describe the problem in a sentence or two.", true);
    $("case-description").focus();
    return;
  }
  await topicsReady();
  const res = await postJSON("/api/support/cases", { topic: $("case-topic").value, description });
  if (!res.ok) {
    formMessage("case-message", res.error, true);
    announce(res.error, { urgent: true });
    return;
  }
  formMessage("case-message", res.data.message);
  announce(res.data.message);
  $("case-description").value = "";
  loadCases();
}

/** Close a case, then move focus to the cases heading. */
async function closeCase(c, button) {
  button.disabled = true;
  const res = await postJSON(`/api/support/cases/${c.id}/close`);
  if (!res.ok) {
    button.disabled = false;
    announce(res.error, { urgent: true });
    return;
  }
  announce(res.data.message);
  await loadCases();
  $("cases-heading").focus();
}

/** Request a callback from the form (name and time are required). */
async function requestCallback(event) {
  event.preventDefault();
  await topicsReady();
  const body = {
    name: $("callback-name").value.trim(),
    preferred_time: $("callback-time").value.trim(),
    topic: $("callback-topic").value,
  };
  if (!body.name) {
    formMessage("callback-message", "Enter the name we should ask for.", true);
    $("callback-name").focus();
    return;
  }
  if (!body.preferred_time) {
    formMessage("callback-message", "Enter a time that suits you, such as weekdays after 5 pm ET.", true);
    $("callback-time").focus();
    return;
  }
  const res = await postJSON("/api/support/callbacks", body);
  if (!res.ok) {
    formMessage("callback-message", res.error, true);
    announce(res.error, { urgent: true });
    return;
  }
  formMessage("callback-message", res.data.message);
  announce(res.data.message);
  $("callback-name").value = "";
  $("callback-time").value = "";
  loadCases();
}

// --- the support chat -----------------------------------------------------------------------------

/** A support action in words, shown under the reply. */
function actionLine(a) {
  if (a.kind === "case_created") return `Case ${a.reference} opened (${a.topic}), routed to ${a.team_member}.`;
  if (a.kind === "callback_requested") return `Callback ${a.reference} requested for ${a.preferred_time} with ${a.team_member}.`;
  if (a.kind === "handoff") return `Handed off to ${a.to}: call (704) 555-0188.`;
  return a.kind;
}

/** One exchange with Support: message, reply, actions and Details. */
function renderTurn(turn) {
  const frag = document.createDocumentFragment();
  frag.append(el("p", "msg msg-you", turn.message));
  const reply = el("div", `msg msg-copper${turn.fallback ? " fallback" : ""}`);
  reply.append(el("span", "visually-hidden", "Support: "), el("p", "msg-text", turn.reply));
  for (const a of turn.actions) reply.append(el("p", "support-action", actionLine(a)));
  const details = el("button", "link-button details-link", "Details");
  details.type = "button";
  details.setAttribute("aria-label", "Details: why did Support do that?");
  details.addEventListener("click", () => showSupportDetails(turn.id, details));
  reply.append(details);
  frag.append(reply);
  return frag;
}

/** Add an exchange to the support conversation. */
function addTurn(turn) {
  $("support-empty").hidden = true;
  $("support-log").append(renderTurn(turn));
  $("support-log").scrollTop = $("support-log").scrollHeight;
}

/** Send a message to Copperline Support and show the reply. */
async function send(text) {
  const message = text.trim();
  if (!message || sending) return;
  sending = true;
  const input = $("support-input");
  input.value = "";
  $("support-send").disabled = true;
  $("support-empty").hidden = true;
  const log = $("support-log");
  const mine = el("p", "msg msg-you", message);
  const thinking = el("p", "msg msg-thinking", "Support is thinking…");
  log.append(mine, thinking);
  log.setAttribute("aria-busy", "true");
  announce("Message sent. Support is thinking.");
  const res = await postJSON("/api/support/messages", { message });
  thinking.remove();
  mine.remove();
  log.removeAttribute("aria-busy");
  sending = false;
  $("support-send").disabled = false;
  if (!res.ok) {
    log.append(el("p", "msg msg-error", res.error));
    announce(res.error, { urgent: true });
    if (res.status !== 429) input.value = message;
    input.focus();
    return;
  }
  addTurn(res.data.turn);
  renderLimitNote($("support-limit"), res.data.limits, "Copperline Support");
  renderCases(res.data.cases);
  renderCallbacks(res.data.callbacks);
  const done = res.data.turn.actions.map(actionLine).join(" ");
  announce(`Support: ${res.data.turn.reply} ${done}`.trim());
  input.focus();
}

/** "Why did Support do that?" for one reply (the shared Details dialog). */
function showSupportDetails(turnId, opener) {
  showDetails(`/api/support/turns/${turnId}/details`, "Why did Support do that?", opener);
}

// --- loading ----------------------------------------------------------------------------------------

/** Draw the screen: static content once, then cases, callbacks, limits and status. */
export async function load() {
  const res = await getJSON("/api/support");
  if (!res.ok) return;
  if (!loaded) {
    renderContact(res.data.contact);
    renderTeam(res.data.team);
    renderArticles(res.data.articles);
    fillTopics(res.data.topics);
    for (const turn of res.data.turns) addTurn(turn);
    loaded = true;
  }
  renderCases(res.data.cases);
  renderCallbacks(res.data.callbacks);
  renderLimitNote($("support-limit"), res.data.limits, "Copperline Support");
  loadStatus();
}

/** Wire the chat, the forms and the refreshes while the screen is open. */
export function init() {
  $("support-form").addEventListener("submit", (event) => {
    event.preventDefault();
    send($("support-input").value);
  });
  for (const chip of document.querySelectorAll("[data-support-prompt]")) {
    chip.addEventListener("click", () => send(chip.dataset.supportPrompt));
  }
  $("case-form").addEventListener("submit", openCase);
  $("callback-form").addEventListener("submit", requestCallback);
  const refresh = () => visible() && load();
  on("page", refresh);
  on("view", refresh);
  on("notices", (notices) => {
    if ((notices || []).some((n) => n.kind === "case_answered")) loadCases();
  });
  // While the screen is open: the simulated replies arrive and the status stays current.
  window.setInterval(() => {
    if (document.visibilityState === "visible" && visible() && loaded) {
      loadCases();
      loadStatus();
    }
  }, 10000);
}
