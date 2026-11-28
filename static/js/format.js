// Formatting only: no arithmetic on figures beyond display rounding.

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

/** Money as $1,234.56. */
export function money(value) {
  return usd.format(value);
}

/** Money with a sign: +$1.55, -$1.55, or $0.00 with none. */
export function signedMoney(value) {
  const sign = value > 0 ? "+" : value < 0 ? "-" : "";
  return sign + usd.format(Math.abs(value));
}

/** Percentages always show two decimals, as the server rounds them. */
export function signedPct(value, digits = 2) {
  const sign = value > 0 ? "+" : value < 0 ? "-" : "";
  return `${sign}${Math.abs(value).toFixed(digits)}%`;
}

/** A percentage with two decimals, no sign. */
export function pct(value, digits = 2) {
  return `${Number(value).toFixed(digits)}%`;
}

/** Shares with up to 4 decimals and thousands separators. */
export function shares(value) {
  return Number(value).toLocaleString("en-US", { maximumFractionDigits: 4 });
}

/** A share count with its noun: "1 share", "2.5 shares". */
export function shareCount(value) {
  return `${shares(value)} ${Number(value) === 1 ? "share" : "shares"}`;
}

/** "up", "down" or "flat" for a signed value. */
export function direction(value) {
  return value > 0 ? "up" : value < 0 ? "down" : "flat";
}

/**
 * Show a change with colour, an arrow and a word for screen readers (never colour alone).
 * `parts` are text pieces such as "+$1.55" and "(+0.82%)".
 */
export function renderChange(el, value, parts) {
  const dir = direction(value);
  el.classList.remove("up", "down", "flat");
  el.classList.add(dir);
  el.replaceChildren();
  const arrow = document.createElement("span");
  arrow.setAttribute("aria-hidden", "true");
  arrow.textContent = dir === "up" ? "▲ " : dir === "down" ? "▼ " : "";
  const word = document.createElement("span");
  word.className = "visually-hidden";
  word.textContent = dir === "up" ? "up " : dir === "down" ? "down " : "unchanged ";
  // No arrow and no sign when nothing has changed: "$0.00 (0.00%)".
  if (dir === "flat") el.append(word, document.createTextNode(parts.join(" ")));
  else el.append(arrow, word, document.createTextNode(parts.join(" ")));
}

/** A stored timestamp as the visitor's local hours and minutes. */
export function timeOfDay(iso) {
  const date = new Date(iso);
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
