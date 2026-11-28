// The first-visit "Before you start" card (must be acknowledged) and the Reset dialog.

import { getJSON, postJSON } from "./api.js";
import { $ } from "./dom.js";
import { announce, emit } from "./state.js";

/** The first-visit card, until the visitor has read it (Escape doesn't skip it). */
export async function showWelcomeIfNeeded(me) {
  if (me && me.acknowledged) return;
  const dialog = $("welcome");
  dialog.addEventListener("cancel", (event) => event.preventDefault()); // Escape doesn't skip it
  dialog.showModal();
  $("welcome-ok").focus();
}

/** Remember on the server that the card was read, then start the tour. */
async function acknowledge() {
  const button = $("welcome-ok");
  button.disabled = true;
  const res = await postJSON("/api/me/acknowledge");
  button.disabled = false;
  if (res.ok) {
    $("welcome").close();
    emit("acknowledged");
  }
}

/** Reset the portfolio after the visitor confirms. */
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

/** This visitor's state (has the first-visit card been read?). */
export async function loadMe() {
  const res = await getJSON("/api/me");
  return res.ok ? res.data : null;
}

let resetOpener = null;

/** Wire the first-visit card and the Reset dialog (focus returns to its opener). */
export function init() {
  $("welcome-ok").addEventListener("click", acknowledge);
  for (const id of ["reset-open", "reset-open-phone"]) {
    $(id).addEventListener("click", (event) => {
      resetOpener = event.currentTarget;
      $("reset-dialog").showModal();
      $("reset-cancel").focus();
    });
  }
  $("reset-cancel").addEventListener("click", () => $("reset-dialog").close());
  $("reset-confirm").addEventListener("click", reset);
  // Focus goes back to the button that opened the dialog.
  $("reset-dialog").addEventListener("close", () => (resetOpener || $("reset-open")).focus());
}
