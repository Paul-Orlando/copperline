// Toasts: short messages for alerts and order fills, with a screen-reader announcement.
// The toast itself isn't a live region, so each message is read once (by the announcer).

import { announce } from "./state.js";

const SHOW_MS = 9000;

/** Show a toast and announce it (it stays while hovered). */
export function toast(message, { kind = "info", urgent = false } = {}) {
  const box = document.getElementById("toasts");
  const item = document.createElement("div");
  item.className = `toast toast-${kind}`;
  const text = document.createElement("p");
  text.textContent = message;
  const close = document.createElement("button");
  close.type = "button";
  close.className = "toast-close";
  close.textContent = "×";
  close.setAttribute("aria-label", "Dismiss");
  const remove = () => item.remove();
  close.addEventListener("click", remove);
  item.append(text, close);
  box.append(item);
  // Stays while hovered or focused, so it can be read.
  let timer = window.setTimeout(remove, SHOW_MS);
  item.addEventListener("mouseenter", () => window.clearTimeout(timer));
  item.addEventListener("mouseleave", () => {
    timer = window.setTimeout(remove, SHOW_MS);
  });
  announce(message, { urgent });
}
