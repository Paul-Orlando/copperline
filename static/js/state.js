// Shared state and a tiny event bus, so each part of the screen can react to the others.

export const state = {
  quotes: new Map(), // ticker -> latest quote from the server (price, change, name, sector)
  names: new Map(), // ticker -> company name
  watchlist: [],
  selected: null,
  portfolio: null,
  serverTime: null,
  events: [], // today's simulated market events, newest first
};

const listeners = new Map();

/** Listen for an event on the screen's tiny event bus. */
export function on(event, fn) {
  if (!listeners.has(event)) listeners.set(event, []);
  listeners.get(event).push(fn);
}

/** Tell every listener of an event. */
export function emit(event, detail) {
  for (const fn of listeners.get(event) || []) fn(detail);
}

export const phoneQuery = window.matchMedia("(max-width: 760px)");
export const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

const announcer = () => document.getElementById("announcer");
const alerter = () => document.getElementById("alerter");

/** Read a message to screen-reader users: fills politely, errors assertively. */
export function announce(message, { urgent = false } = {}) {
  const region = urgent ? alerter() : announcer();
  region.textContent = "";
  window.setTimeout(() => {
    region.textContent = message;
  }, 50);
}
