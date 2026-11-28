// Demo limits on screen: a plain note when a visitor is close to an hourly limit, and the
// demo-saver message once the day's AI budget is used up. The server counts everything; this
// only shows what it reports.

/**
 * Show or hide a limit note.
 * @param {HTMLElement} el  the note element (#copper-limit or #support-limit)
 * @param {object} limits   {remaining, messages_per_hour, close_to_limit, saver_mode, saver_message}
 * @param {string} agent    "Copper" or "Copperline Support", for the wording
 */
export function renderLimitNote(el, limits, agent) {
  if (!el || !limits) return;
  let text = "";
  if (limits.saver_mode) {
    text = limits.saver_message;
  } else if (limits.remaining === 0) {
    text = `You've used all ${limits.messages_per_hour} messages to ${agent} this hour.`;
  } else if (limits.remaining <= limits.close_to_limit) {
    const word = limits.remaining === 1 ? "message" : "messages";
    text = `${limits.remaining} ${word} to ${agent} left this hour.`;
  }
  el.textContent = text;
  el.hidden = text === "";
}

/** A sentence for the order ticket when few trades are left this hour ("" otherwise). */
export function tradesLeftText(left) {
  if (left === undefined || left === null || left > 5) return "";
  if (left === 0) return " That was your last trade this hour.";
  return ` ${left} trade${left === 1 ? "" : "s"} left this hour.`;
}
