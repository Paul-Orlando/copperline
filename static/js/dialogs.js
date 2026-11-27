// The first-visit "Before you start" card (must be acknowledged) and the Reset dialog.

import { getJSON, postJSON } from "./api.js";
import { announce, emit } from "./state.js";

const $ = (id) => document.getElementById(id);

export async function showWelcomeIfNeeded(me) {
  if (me && me.acknowledged) return;
  const dialog = $("welcome");
  dialog.addEventListener("cancel", (event) => event.preventDefault()); // Escape doesn't skip it
  dialog.showModal();
  $("welcome-ok").focus();
}

async function acknowledge() {
  const button = $("welcome-ok");
  button.disabled = true;
  const res = await postJSON("/api/me/acknowledge");
  button.disabled = false;
  if (res.ok) $("welcome").close();
}

async function reset() {
  const button = $("reset-confirm");
  button.disabled = true;
  const res = await postJSON("/api/portfolio/reset", { confirm: true });
  button.disabled = false;
  $("reset-dialog").close();
  if (!res.ok) {
    announce(res.error, { urgent: true });
    return;
  }
  announce(res.data.message);
  emit("portfolio", res.data);
  emit("reset");
}

export async function loadMe() {
  const res = await getJSON("/api/me");
  return res.ok ? res.data : null;
}

export function init() {
  $("welcome-ok").addEventListener("click", acknowledge);
  $("reset-open").addEventListener("click", () => {
    $("reset-dialog").showModal();
    $("reset-cancel").focus();
  });
  $("reset-cancel").addEventListener("click", () => $("reset-dialog").close());
  $("reset-confirm").addEventListener("click", reset);
  $("reset-dialog").addEventListener("close", () => $("reset-open").focus());
}
