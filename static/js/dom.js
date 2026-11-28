// Small DOM helpers shared by every screen. Text is always set with textContent, never as HTML,
// so nothing from the server or the model can inject markup.

/** The element with this id. */
export const $ = (id) => document.getElementById(id);

/**
 * A new element.
 * @param {string} tag        the element name, e.g. "p"
 * @param {string} className  space-separated classes ("" for none)
 * @param {string} [text]     its text, set with textContent
 */
export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** A CSS custom property's value for the current theme, e.g. cssVar("--copper"). */
export function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** A table cell holding text or another element. */
export function cell(content, className = "") {
  const td = el("td", className);
  if (content instanceof Node) td.append(content);
  else td.textContent = content;
  return td;
}
