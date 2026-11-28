// Night mode (dark, the default) and day mode (light), both with the copper accent. The first
// visit follows the system setting; the visitor's choice is remembered in this browser.

import { emit } from "./state.js";

const KEY = "copperline-theme";

/** "dark" (night mode) or "light" (day mode). */
export function current() {
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

/** Every toggle's label and screen-reader hint, and the browser's theme colour. */
function render() {
  const dark = current() === "dark";
  for (const button of document.querySelectorAll(".theme-toggle")) {
    // The visible label names the mode you're in; the full name also says what a press does.
    button.querySelector(".theme-label").textContent = dark ? "Night mode" : "Day mode";
    let hint = button.querySelector(".theme-hint");
    if (!hint) {
      hint = document.createElement("span");
      hint.className = "visually-hidden theme-hint";
      button.append(hint);
    }
    hint.textContent = dark ? " (switch to day mode)" : " (switch to night mode)";
    button.classList.toggle("is-light", !dark);
  }
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = dark ? "#111315" : "#f6f3ef";
}

/** Switch theme, remember it in this browser, and tell listeners (the charts). */
export function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try {
    window.localStorage.setItem(KEY, theme);
  } catch {
    // Private browsing: the choice lasts for this page only.
  }
  render();
  emit("theme", theme);
}

/** Draw the toggles and wire them. */
export function init() {
  render();
  for (const button of document.querySelectorAll(".theme-toggle")) {
    button.removeAttribute("aria-pressed");
    button.addEventListener("click", () => setTheme(current() === "dark" ? "light" : "dark"));
  }
}
