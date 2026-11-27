// Night mode (dark, the default) and day mode (light), both with the copper accent. The first
// visit follows the system setting; the visitor's choice is remembered in this browser.

import { emit } from "./state.js";

const KEY = "copperline-theme";

export function current() {
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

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

export function init() {
  render();
  for (const button of document.querySelectorAll(".theme-toggle")) {
    button.removeAttribute("aria-pressed");
    button.addEventListener("click", () => setTheme(current() === "dark" ? "light" : "dark"));
  }
}
