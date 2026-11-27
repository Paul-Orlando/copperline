"use strict";

document.addEventListener("DOMContentLoaded", async () => {
  const el = document.getElementById("health-status");
  try {
    const res = await fetch("/api/health", { cache: "no-store" });
    const body = await res.json();
    el.textContent = res.ok && body.status === "ok" ? "ok" : "unavailable";
  } catch {
    el.textContent = "unavailable";
  }
});
