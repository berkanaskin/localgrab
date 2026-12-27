// Talks to the local server. Shared by the service worker and the popup.

export const SERVER = "http://127.0.0.1:8791";

async function post(path, body, token) {
  try {
    const reply = await fetch(SERVER + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(token && { "X-Localgrab-Token": token }) },
      body: JSON.stringify(body),
      credentials: "omit",
    });
    return await reply.json();
  } catch {
    return { ok: false, error: "offline" };
  }
}

export async function call(path, body = {}) {
  let { token } = await chrome.storage.session.get("token");
  for (let attempt = 0; attempt < 2; attempt++) {
    if (!token) {
      const pair = await post("/pair", {});
      if (!pair.ok) return pair;
      token = pair.token;
      await chrome.storage.session.set({ token });
    }
    const reply = await post(path, body, token);
    if (reply.error !== "pair") return reply;
    token = null; // the server was reinstalled, pair again
  }
  return { ok: false, error: "forbidden" };
}

export function webUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url : null;
  } catch {
    return null;
  }
}

// ---- "Use my login": off by default, switched on per site ----

export const siteOf = (url) => webUrl(url)?.hostname.replace(/^www\./, "") ?? "";

// Cookies set on a parent domain need permission for that parent too.
export function sitePatterns(url) {
  const labels = webUrl(url).hostname.split(".");
  const hosts = [labels.join(".")];
  if (!/^[\d.]+$/.test(hosts[0]) && !hosts[0].startsWith("[")) {
    for (let i = 1; i < labels.length - 1; i++) {
      const parent = labels.slice(i).join(".");
      if (!/^(com?|org|net|gov|edu|ac)\.[a-z]{2}$/.test(parent)) hosts.push(parent);
    }
  }
  return hosts.map((h) => `*://${h}/*`);
}

export async function loginOn(url) {
  const { login = {} } = await chrome.storage.local.get("login");
  return !!login[siteOf(url)] &&
    chrome.permissions.contains({ permissions: ["cookies"], origins: sitePatterns(url) });
}

export async function setLogin(url, on) {
  const { login = {} } = await chrome.storage.local.get("login");
  if (on) login[siteOf(url)] = true;
  else delete login[siteOf(url)];
  await chrome.storage.local.set({ login });
  if (!Object.keys(login).length) await chrome.permissions.remove({ permissions: ["cookies"] }).catch(() => {});
}

// Only cookies of sites where the login switch is on. A stream on another site gets none of its own.
async function cookiesFor(page, target) {
  if (!page || !(await loginOn(page)) || !chrome.cookies) return undefined;
  const found = new Map();
  const urls = target !== page && (await loginOn(target)) ? [page, target] : [page];
  for (const url of urls) {
    for (const c of await chrome.cookies.getAll({ url }).catch(() => [])) {
      const { domain, path, name, value, secure, httpOnly, expirationDate } = c;
      found.set(`${domain}|${path}|${name}`, { domain, path, name, value, secure, httpOnly, expirationDate });
    }
  }
  return [...found.values()];
}

export async function formats(url) {
  return call("/formats", { url, cookies: await cookiesFor(url, url) });
}

// page: the page the address was found on, if it is not the page itself (a captured stream).
export async function download(url, { page, title, format } = {}) {
  return call("/download", {
    url, title, format, referer: page && page !== url ? page : undefined,
    cookies: await cookiesFor(page || url, url),
  });
}
