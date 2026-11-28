// Copper panel: the conversation, order cards (Approve, Edit, Decline), the auto-execute
// switch and "Why did Copper do that?". Every figure comes from the server; text is set with
// textContent only.

import { getJSON, postJSON } from "./api.js";
import { money, shares } from "./format.js";
import { announce, emit } from "./state.js";

const $ = (id) => document.getElementById(id);
let sending = false;
let autoExecute = false;

const STATUS_TEXT = {
  proposed: "Waiting for your approval",
  approved: "Approved",
  declined: "Declined: nothing changed",
  failed: "Not carried out",
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const TYPE_NAMES = { limit: "limit", stop: "stop", stop_limit: "stop-limit" };

function cardTitle(card) {
  if (card.kind === "watchlist") {
    return card.action === "add"
      ? `Add ${card.ticker} to watchlist`
      : `Remove ${card.ticker} from watchlist`;
  }
  if (card.kind === "alert") return `Alert when ${card.ticker} goes ${card.condition} ${money(card.alert_price)}`;
  if (card.kind === "cancel") return `Cancel order #${card.target_order_id} (${card.ticker})`;
  const verb = card.side === "buy" ? "Buy" : "Sell";
  const type = TYPE_NAMES[card.order_type] ? ` (${TYPE_NAMES[card.order_type]})` : "";
  return `${verb} ${shares(card.quantity)} ${card.ticker}${type}`;
}

function kindLabel(card) {
  if (card.kind === "watchlist") return ["Watchlist", "watch"];
  if (card.kind === "alert") return ["Alert", "watch"];
  if (card.kind === "cancel") return ["Cancel", "watch"];
  const verb = card.side === "buy" ? "Buy" : "Sell";
  const type = TYPE_NAMES[card.order_type];
  return [type ? `${verb} ${type}` : verb, card.side];
}

function statusLine(card) {
  let text = STATUS_TEXT[card.status] || card.status;
  if (card.status === "approved" && card.auto) text = "Done by auto-execute";
  if (card.status === "approved" && card.order_id) text += ` · order #${card.order_id}`;
  if (card.status === "failed" && card.reason) text += `: ${card.reason}`;
  if (card.status === "proposed" && card.note && card.kind !== "cancel") text += `. ${card.note}`;
  return text;
}

function renderCard(card) {
  const title = cardTitle(card);
  const article = el("article", `order-card status-${card.status}`);
  article.dataset.cardId = String(card.id);
  article.setAttribute("aria-label", `Order card: ${title}`);

  const head = el("div", "card-head");
  const [label, tone] = kindLabel(card);
  const kind = el("span", `card-kind ${tone}`, label);
  const short = card.kind === "trade" ? title.replace(/^(Buy|Sell) /, "").replace(/ \(.*\)$/, "") : title;
  head.append(kind, el("strong", "card-title", short));
  if (card.name) head.append(el("span", "card-name", card.name));
  article.append(head);

  const figures = el("dl", "card-figures");
  const add = (label, value) => {
    const div = el("div");
    div.append(el("dt", "", label), el("dd", "num", value));
    figures.append(div);
  };
  if (card.kind === "alert") {
    add("Alert when", `${card.condition} ${money(card.alert_price)}`);
    add("Price now", money(card.estimated_price));
    article.append(figures, el("p", "card-note", "An alert tells you once; it never trades."));
  }
  if (card.kind === "cancel" && card.note) article.append(el("p", "card-note", card.note));
  if (card.kind === "trade") {
    const pending = card.order_type && card.order_type !== "market";
    if (!pending) add("Price now", money(card.estimated_price));
    if (card.stop_price) add("Stop price", money(card.stop_price));
    if (card.limit_price) add("Limit price", money(card.limit_price));
    const at = pending ? " at that price" : "";
    add((card.side === "buy" ? "Estimated cost" : "Estimated proceeds") + at, money(card.estimated_total));
    if (card.amount) add("You asked for", money(card.amount));
    article.append(figures);
    if (card.derived) article.append(el("p", "card-note", card.derived));
    const risk = el("p", `card-risk ${card.risk_ok ? "ok" : "bad"}`);
    risk.textContent = card.risk_ok
      ? "Risk check passed."
      : `Risk would reject this: ${card.risk_reason}`;
    article.append(risk);
  }

  const status = el("p", "card-status", statusLine(card));
  status.tabIndex = -1;
  article.append(status);

  if (card.status === "proposed") {
    const actions = el("div", "card-actions");
    const button = (label, cls, handler) => {
      const b = el("button", `btn ${cls}`, label);
      b.type = "button";
      b.setAttribute("aria-label", `${label}: ${title}`);
      b.addEventListener("click", () => handler(card, article, b));
      actions.append(b);
    };
    button("Approve", "btn-primary", approve);
    if (card.kind === "trade") button("Edit", "", edit);
    button("Decline", "btn-quiet", decline);
    article.append(actions);
  }
  return article;
}

function replaceCard(article, card) {
  const fresh = renderCard(card);
  article.replaceWith(fresh);
  fresh.querySelector(".card-status").focus();
  return fresh;
}

async function approve(card, article, button) {
  for (const b of article.querySelectorAll(".card-actions button")) b.disabled = true;
  button.textContent = "Approving…";
  const res = await postJSON(`/api/copper/cards/${card.id}/approve`);
  if (!res.ok) {
    for (const b of article.querySelectorAll(".card-actions button")) b.disabled = false;
    button.textContent = "Approve";
    announce(res.error, { urgent: true });
    article.querySelector(".card-status").textContent = res.error;
    return;
  }
  replaceCard(article, res.data.card);
  announce(res.data.message, { urgent: res.data.card.status === "failed" });
  if (res.data.portfolio) emit("portfolio", res.data.portfolio);
  if (res.data.order) emit("filled", res.data.order);
  if (res.data.watchlist_changed) emit("watchlist-changed");
  if (res.data.orders_changed) emit("orders-changed");
}

async function decline(card, article) {
  for (const b of article.querySelectorAll(".card-actions button")) b.disabled = true;
  const res = await postJSON(`/api/copper/cards/${card.id}/decline`);
  if (!res.ok) {
    for (const b of article.querySelectorAll(".card-actions button")) b.disabled = false;
    announce(res.error, { urgent: true });
    return;
  }
  replaceCard(article, res.data.card);
  announce(res.data.message);
}

function edit(card, article, button) {
  // The order ticket opens with the card's details; the card stays until approved or declined.
  emit("select", { ticker: card.ticker });
  emit("open-ticket", {
    side: card.side,
    quantity: card.quantity,
    orderType: card.order_type || "market",
    limitPrice: card.limit_price,
    stopPrice: card.stop_price,
    opener: button,
  });
  announce(`Order ticket filled in: ${cardTitle(card)}. Check it, then place the order.`);
}

function renderTurn(turn) {
  const frag = document.createDocumentFragment();
  frag.append(el("p", "msg msg-you", turn.message));
  const reply = el("div", `msg msg-copper${turn.fallback ? " fallback" : ""}`);
  reply.dataset.turnId = String(turn.id);
  reply.append(el("span", "visually-hidden", "Copper: "), el("p", "msg-text", turn.reply));
  for (const card of turn.cards) reply.append(renderCard(card));
  const details = el("button", "link-button details-link", "Details");
  details.type = "button";
  details.setAttribute("aria-label", "Details: why did Copper do that?");
  details.addEventListener("click", () => showDetails(turn.id, details));
  reply.append(details);
  frag.append(reply);
  return frag;
}

function scrollToEnd() {
  const log = $("copper-log");
  log.scrollTop = log.scrollHeight;
}

function addTurn(turn) {
  $("copper-empty").hidden = true;
  $("copper-log").append(renderTurn(turn));
  scrollToEnd();
}

function spoken(turn) {
  const pending = turn.cards.filter((c) => c.status === "proposed").length;
  const done = turn.cards.filter((c) => c.status === "approved").length;
  let text = `Copper: ${turn.reply}`;
  if (pending) text += ` ${pending} order card${pending > 1 ? "s" : ""} waiting for approval.`;
  if (done) text += ` ${done} carried out by auto-execute.`;
  return text;
}

async function send(message) {
  const text = message.trim();
  if (!text || sending) return;
  sending = true;
  const input = $("copper-input");
  const sendButton = $("copper-send");
  input.value = "";
  sendButton.disabled = true;
  $("copper-empty").hidden = true;
  const log = $("copper-log");
  const mine = el("p", "msg msg-you", text);
  const thinking = el("p", "msg msg-thinking", "Copper is thinking…");
  log.append(mine, thinking);
  log.setAttribute("aria-busy", "true");
  scrollToEnd();
  announce("Message sent. Copper is thinking.");

  const res = await postJSON("/api/copper/messages", { message: text });
  thinking.remove();
  log.removeAttribute("aria-busy");
  sending = false;
  sendButton.disabled = false;
  if (!res.ok) {
    mine.remove();
    const error = el("p", "msg msg-error", res.error);
    log.append(error);
    scrollToEnd();
    announce(res.error, { urgent: true });
    if (res.status !== 429) input.value = text;
    input.focus();
    return;
  }
  mine.remove();
  addTurn(res.data.turn);
  announce(spoken(res.data.turn));
  if (res.data.turn.cards.some((c) => c.status === "approved")) {
    emit("portfolio", res.data.portfolio);
    emit("filled");
  }
  input.focus();
}

function renderSwitch() {
  const sw = $("auto-execute");
  sw.setAttribute("aria-checked", String(autoExecute));
  $("auto-execute-help").textContent = autoExecute
    ? "Auto-execute is on: trades up to $2,500 each, 3 per message, run after the Risk check. Others wait for your approval."
    : "Auto-execute is off: every trade waits for your approval.";
  $("auto-execute-help").classList.toggle("on", autoExecute);
}

async function toggleAutoExecute() {
  const res = await postJSON("/api/copper/auto-execute", { on: !autoExecute });
  if (!res.ok) {
    announce(res.error, { urgent: true });
    return;
  }
  autoExecute = res.data.auto_execute;
  renderSwitch();
  announce($("auto-execute-help").textContent);
}

async function showDetails(turnId, opener) {
  const dialog = $("details-dialog");
  const body = $("details-body");
  $("details-heading").textContent = "Why did Copper do that?"; // the dialog is shared with Support
  body.replaceChildren(el("p", "muted", "Loading…"));
  dialog.showModal();
  $("details-close").focus();
  dialog.addEventListener("close", () => opener.focus(), { once: true });
  const res = await getJSON(`/api/copper/turns/${turnId}/details`);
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
  const raw = el("details", "details-raw");
  raw.append(el("summary", "", "Show the data Copper was given"));
  const pre = el("pre", "", JSON.stringify(d.data, null, 2));
  // It scrolls, so it takes keyboard focus (arrow keys scroll it).
  pre.tabIndex = 0;
  pre.setAttribute("role", "region");
  pre.setAttribute("aria-label", "The data Copper was given");
  raw.append(pre);
  parts.push(raw);
  body.replaceChildren(...parts);
}

export async function load() {
  const res = await getJSON("/api/copper");
  if (!res.ok) return;
  autoExecute = res.data.auto_execute;
  renderSwitch();
  for (const turn of res.data.turns) addTurn(turn);
}

export function init() {
  $("copper-form").addEventListener("submit", (event) => {
    event.preventDefault();
    send($("copper-input").value);
  });
  for (const chip of document.querySelectorAll("[data-prompt]")) {
    chip.addEventListener("click", () => send(chip.dataset.prompt));
  }
  $("auto-execute").addEventListener("click", toggleAutoExecute);
  $("details-close").addEventListener("click", () => $("details-dialog").close());
}
