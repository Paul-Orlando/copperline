// The owner's Operations view: a passcode form, then totals across all visitors. Every figure
// comes from the server; text is set with textContent only.

import { getJSON, postJSON } from "./api.js";
import { $, el } from "./dom.js";
import { money } from "./format.js";

/** One panel of totals: a heading and [label, value] rows. */
function card(title, rows) {
  const section = el("section", "panel ops-card");
  const id = `ops-${title.toLowerCase().replace(/[^a-z]+/g, "-")}`;
  section.setAttribute("aria-labelledby", id);
  const heading = el("h2", "panel-title", title);
  heading.id = id;
  const list = el("dl", "ops-figures");
  for (const [label, value] of rows) {
    const div = el("div");
    div.append(el("dt", "", label), el("dd", "num", String(value)));
    list.append(div);
  }
  section.append(heading, list);
  return section;
}

const usd = (v) => `$${Number(v).toFixed(4)}`;

/** Every totals panel, then show them in place of the passcode form. */
function render(t) {
  const h = t.ai_health;
  const c = t.cost;
  const cards = [
    card("Visitors", [
      ["Total", t.visitors.total],
      ["New in the last 24 hours", t.visitors.new_last_24h],
    ]),
    card("Activity", [
      ["Copper messages", t.copper_messages.total],
      ["Copper messages, last 24 hours", t.copper_messages.last_24h],
      ["Trades filled", t.trades.total],
      ["Trades filled, last 24 hours", t.trades.last_24h],
    ]),
    card("Order cards", [
      ["Proposed", t.cards.proposed],
      ["Approved by visitors", t.cards.approved],
      ["Auto-executed", t.cards.auto_executed],
      ["Declined", t.cards.declined],
      ["Not carried out", t.cards.failed],
    ]),
    card("AI health", [
      ["AI replies", h.replies],
      ["Average reply time", `${h.average_seconds.toFixed(2)} s`],
      ["95th-percentile reply time", `${h.p95_seconds.toFixed(2)} s`],
      ["Failed calls", h.failed_calls],
      ["Grounding retries", h.grounding_retries],
      ["Malformed-reply retries", h.json_retries],
      ["Figures withheld", h.withheld_figures],
      ["Fallback replies", h.fallback_replies],
      ["Data missing before a call (no call made)", h.context_missing],
      ["Context may have been dropped (reply not shown)", h.context_dropped],
    ]),
    card("Today's AI budget", [
      ["Estimated spend today (UTC)", usd(t.today.ai_spend_usd)],
      ["Daily budget", usd(t.today.daily_budget_usd)],
      ["Demo-saver mode", t.today.saver_mode ? "On: scripted assistants until midnight UTC" : "Off"],
    ]),
    card("Limits reached", [
      ["Copper messages (per visitor)", t.limits_reached.copper_visitor],
      ["Support messages (per visitor)", t.limits_reached.support_visitor],
      ["AI messages (per address)", t.limits_reached.ai_address],
      ["Trades an hour", t.limits_reached.trades],
    ]),
    card("Estimated AI cost", [
      ["Monthly cap", money(c.monthly_cap_usd)],
      ["Daily budget", usd(c.daily_budget_usd)],
      ["Month to date", usd(c.month_to_date_usd)],
      ["Month to date, share of cap", c.month_to_date_pct_of_cap === null ? "—" : `${c.month_to_date_pct_of_cap.toFixed(2)}%`],
      ...c.last_7_days.map((d) => [d.date, `${usd(d.cost_usd)}${d.cost_usd > c.daily_budget_usd ? " (over the daily budget)" : ""}`]),
    ]),
    // Only the signed-in owner's own address: is the per-address limit seeing real visitors?
    card("Your address, as the limits see it", [
      ["Counted as", t.you.address_counted],
      ["Request came from", t.you.connected_from],
      ["Read from X-Forwarded-For", t.you.forwarded_header_used ? "Yes (trusted proxy)" : "No"],
      ["Trusted proxies", t.you.trusted_proxies],
    ]),
  ];
  const note = el("p", "small muted ops-note", `Totals only, generated ${t.generated_at}. ${c.estimate_note}`);
  $("ops-summary").replaceChildren(...cards, note);
  $("ops-summary").hidden = false;
  $("ops-login").hidden = true;
  $("ops-logout").hidden = false;
}

const yesNo = (v) => (v ? "Yes" : "No");

/** The AI key check: facts about the loaded key (never the key), OpenRouter's answer for it,
 * the exact request the app builds, and settings or environment that differ from a local run. */
function renderAiCheck(a) {
  const k = a.key;
  const o = a.openrouter;
  const r = a.request;
  const s = a.settings;
  const rows = [
    ["Key set", yesNo(k.set)],
    ["Length", k.length],
    ["Starts with OpenRouter's key prefix", yesNo(k.starts_with_sk_or_v1)],
    ["Contains spaces", yesNo(k.has_spaces)],
    ["Contains quotes", yesNo(k.has_quotes)],
    ["Contains line breaks", yesNo(k.has_line_breaks)],
    ["Other unusual characters", yesNo(k.has_other_unusual_characters)],
    ["Space at either end", yesNo(k.space_at_either_end)],
    ["Last 4 characters", k.last_4 || "—"],
    ["OpenRouter key check", `${o.status ?? "no answer"} from ${o.url}`],
    ["Accepted by OpenRouter", yesNo(o.accepted)],
  ];
  if (o.accepted) {
    rows.push(
      ["Key label", o.label ?? "—"],
      ["Key limit", o.limit === null || o.limit === undefined ? "none" : `$${o.limit}`],
      ["Limit remaining", o.limit_remaining ?? "—"],
      ["Limit resets", o.limit_reset ?? "never"],
      ["Usage", o.usage ?? "—"],
    );
  } else if (o.detail) {
    rows.push(["OpenRouter said", o.detail]);
  }
  if (r.built) {
    rows.push(["AI request", `${r.method} ${r.url}`]);
    for (const [name, value] of Object.entries(r.headers)) rows.push([`Header: ${name}`, String(value)]);
    rows.push(["Model and provider", `${r.model} · ${JSON.stringify(r.provider)}`]);
  } else {
    rows.push(["AI request", r.detail]);
  }
  const changed = Object.entries(s.request_settings_changed);
  rows.push([
    "Request settings changed from the defaults",
    changed.length ? changed.map(([n, v]) => `${n} = ${v.value} (default ${v.default})`).join("; ") : "None",
  ]);
  rows.push(["Secrets", Object.entries(s.secrets).map(([n, v]) => `${n}: ${v}`).join(", ")]);
  const env = Object.keys(s.environment);
  rows.push(["Environment that can change requests", env.length ? `${env.join(", ")} set` : "None set"]);
  $("ops-summary").append(card("AI key check", rows));
}

/** Fetch the totals (works only with a valid owner session), then the AI key check. */
async function load() {
  const res = await getJSON("/api/ops/summary");
  if (res.ok) {
    render(res.data);
    const check = await getJSON("/api/ops/ai-check");
    if (check.ok) renderAiCheck(check.data);
  }
  return res.ok;
}

/** Send the passcode; on success, show the totals. */
async function login(event) {
  event.preventDefault();
  const message = $("ops-message");
  const res = await postJSON("/api/ops/login", { passcode: $("ops-passcode").value });
  $("ops-passcode").value = "";
  if (!res.ok) {
    message.textContent = res.error;
    message.classList.add("error");
    $("ops-passcode").focus();
    return;
  }
  message.textContent = "";
  await load();
  $("ops-main").focus();
}

/** End the session and show the passcode form again. */
async function logout() {
  await postJSON("/api/ops/logout");
  $("ops-summary").hidden = true;
  $("ops-login").hidden = false;
  $("ops-logout").hidden = true;
  $("ops-passcode").focus();
}

$("ops-form").addEventListener("submit", login);
$("ops-logout").addEventListener("click", logout);
load();
