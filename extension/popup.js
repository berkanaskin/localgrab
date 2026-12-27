import { call, download, formats, loginOn, setLogin, sitePatterns, siteOf, webUrl } from "./api.js";

const $ = (id) => document.getElementById(id);
const t = (key, ...args) => chrome.i18n.getMessage(key, args.map(String));
const ALL_PAGES = { origins: ["*://*/*"] };

document.documentElement.lang = chrome.i18n.getUILanguage();
for (const el of document.querySelectorAll("[data-i18n]")) el.textContent = t(el.dataset.i18n);
for (const el of document.querySelectorAll("[data-i18n-placeholder]")) el.placeholder = t(el.dataset.i18nPlaceholder);
for (const el of document.querySelectorAll("[data-i18n-label]")) el.ariaLabel = t(el.dataset.i18nLabel);

function make(tag, props = {}, ...children) {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children.filter(Boolean));
  return el;
}

function size(bytes) {
  if (!bytes) return "";
  const units = ["KB", "MB", "GB"];
  let n = bytes / 1024, i = 0;
  while (n >= 1024 && i < 2) { n /= 1024; i++; }
  return `${n.toLocaleString(undefined, { maximumFractionDigits: n < 10 && i ? 1 : 0 })} ${units[i]}`;
}

function say(reply) {
  const text = reply?.ok === false ? t(`error_${reply.error}`) || t("error_other") : "";
  $("message").textContent = reply?.detail ? `${text} ${reply.detail}` : text;
  $("message").hidden = !text;
}

async function start(url, options, button) {
  if (button) button.disabled = true;
  const reply = await download(url, options);
  if (button) button.disabled = false;
  say(reply);
  if (reply.ok) chrome.runtime.sendMessage({ type: "watch" });
  await refresh();
  return reply.ok;
}

// ---- this page ----

const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
const page = webUrl(tab?.url)?.href;

if (page) {
  $("page").hidden = false;
  $("page-title").textContent = tab.title || page;
  $("login-label").textContent = t("login", siteOf(page));
  $("login").checked = await loginOn(page);
}

$("best").onclick = () => start(page, {}, $("best"));

$("more").onclick = async () => {
  $("more").disabled = true;
  $("more").textContent = t("looking");
  const reply = await formats(page);
  $("more").disabled = false;
  $("more").textContent = t("more");
  say(reply.ok && !reply.formats.length ? { ok: false, error: "no_formats" } : reply);
  $("formats").replaceChildren(...(reply.formats ?? []).map((f) => {
    const button = make("button", {}, `${f.height}p`, f.size ? make("small", { textContent: size(f.size) }) : null);
    button.onclick = () => start(page, { format: f.format }, button);
    return make("li", {}, button);
  }));
  $("formats").hidden = !reply.formats?.length;
};

// The choice is stored before asking: the permission prompt can close this popup.
$("login").onchange = async () => {
  const want = $("login").checked;
  const asked = want ? chrome.permissions.request({ permissions: ["cookies"], origins: sitePatterns(page) }) : null;
  await setLogin(page, want);
  if (want && !(await asked)) await setLogin(page, false);
  if (!want && !(await chrome.permissions.contains(ALL_PAGES))) {
    await chrome.permissions.remove({ origins: sitePatterns(page) }).catch(() => {});
  }
  $("login").checked = await loginOn(page);
};

// ---- streams ----

$("detect").checked = await chrome.permissions.contains(ALL_PAGES);
$("detect").onchange = async () => {
  await ($("detect").checked ? chrome.permissions.request(ALL_PAGES) : chrome.permissions.remove(ALL_PAGES));
  $("detect").checked = await chrome.permissions.contains(ALL_PAGES);
  if (page) $("login").checked = await loginOn(page);
  await showStreams();
};

let shown = "";
async function showStreams() {
  const key = `tab_${tab?.id}`;
  const { [key]: list = [] } = await chrome.storage.session.get(key);
  const visible = $("detect").checked && page ? list : [];
  const now = JSON.stringify([$("detect").checked, visible]);
  if (now === shown) return;
  shown = now;
  $("streams").hidden = !$("detect").checked;
  $("streams").replaceChildren(...visible.map((s) => {
    const url = new URL(s.url);
    const button = make("button", { textContent: t("get") });
    button.onclick = () => start(s.url, { page, title: tab.title }, button);
    return make("li", {},
      make("span", { className: "name", textContent: url.pathname.split("/").pop() || url.hostname, title: s.url }),
      make("small", { textContent: `${s.kind.toUpperCase()} · ${url.hostname}` }), button);
  }));
  if (!visible.length) $("streams").append(make("li", {}, make("small", { textContent: t("noStreams") })));
}

// ---- pasted link ----

$("paste").onsubmit = async (event) => {
  event.preventDefault();
  const url = webUrl($("link").value.trim());
  if (!url) return say({ ok: false, error: "bad_url" });
  if (await start(url.href, {}, event.submitter)) $("link").value = "";
};

// ---- downloads ----

async function jobRow(job) {
  const active = ["queued", "downloading", "merging"].includes(job.state);
  let status = t(`state_${job.state}`), action = null;
  if (job.state === "downloading" && job.percent !== null) status += ` ${Math.floor(job.percent)}%`;
  if (job.state === "delivered" || job.state === "done") status += job.size ? ` · ${size(job.size)}` : "";
  if (job.state === "error") status = (job.code && t(`error_${job.code}`)) || job.error || status;
  if (active) action = [t("cancel"), () => call("/cancel", { id: job.id }).then(refresh)];
  if (job.state === "done") {
    const key = `given_${job.id}`;
    const { [key]: given } = await chrome.storage.session.get(key);
    const [item] = given === undefined ? [] : await chrome.downloads.search({ id: given });
    if (given !== undefined && !["in_progress", "complete"].includes(item?.state)) {
      action = [t("save"), () => chrome.runtime.sendMessage({ type: "save", id: job.id })];
    }
  }
  const button = action && make("button", { textContent: action[0], onclick: action[1] });
  const bar = active && make("progress", { max: 100, ariaLabel: job.title });
  if (bar && job.state === "downloading" && job.percent !== null) bar.value = job.percent;
  return make("li", {},
    make("span", { className: "name", textContent: job.title, title: job.title }),
    make("small", { className: job.state === "error" ? "bad" : "", textContent: status }), button, bar);
}

let lastJobs = "";
async function refresh() {
  const reply = await call("/jobs");
  $("main").hidden = !reply.ok;
  $("offline").hidden = reply.ok;
  $("status").textContent = reply.ok ? t("ready") : "";
  if (!reply.ok) return;
  const rows = await Promise.all(reply.jobs.map(jobRow));
  const now = rows.map((r) => r.outerHTML).join();
  $("jobs-box").hidden = !rows.length;
  $("clear").hidden = !reply.jobs.some((j) => ["delivered", "error", "cancelled"].includes(j.state));
  if (now !== lastJobs) $("jobs").replaceChildren(...rows); // keeps focus and scroll while nothing changes
  lastJobs = now;
}

$("clear").onclick = () => call("/clear").then(refresh);

await refresh();
await showStreams();
$("noffmpeg").hidden = (await call("/ping")).ffmpeg !== false;
chrome.runtime.sendMessage({ type: "watch" });
setInterval(refresh, 1000);
setInterval(showStreams, 1000);
