// Runs before the page paints, so there's no flash of the wrong theme: the visitor's saved
// choice, or the system setting on a first visit. (theme.js handles the toggle.)
(function () {
  var theme = null;
  try {
    theme = window.localStorage.getItem("copperline-theme");
  } catch (e) {
    theme = null;
  }
  if (theme !== "light" && theme !== "dark") {
    theme = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  document.documentElement.setAttribute("data-theme", theme);
})();
