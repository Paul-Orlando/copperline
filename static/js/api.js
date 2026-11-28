// Small JSON helpers. Every figure on screen comes from these server responses.

/** A JSON request; never throws: returns {ok, status, data, error} with a plain error. */
async function request(method, url, body) {
  const options = { method, headers: { Accept: "application/json" }, cache: "no-store" };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(url, options);
  } catch {
    return { ok: false, status: 0, data: null, error: "Can't reach Copperline right now. Check your connection." };
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  const error = res.ok ? null : (data && data.error) || "Something went wrong. Please try again.";
  return { ok: res.ok, status: res.status, data, error };
}

export const getJSON = (url) => request("GET", url);
export const postJSON = (url, body = {}) => request("POST", url, body);
export const deleteJSON = (url) => request("DELETE", url);
