import { SERVER, call, download, webUrl } from "./api.js";

const badge = (tabId, text, color = "#0f766e") => {
  if (!(tabId >= 0)) return;
  chrome.action.setBadgeText({ tabId, text }).catch(() => {});
  chrome.action.setBadgeBackgroundColor({ tabId, color }).catch(() => {});
};

// ---- Stream detection. Sees nothing until the user grants access to pages in the popup. ----

const MEDIA_URL = /\.(m3u8|mpd|mp4|webm|mov|m4v)(?=[?#]|$)/i;
const MEDIA_TYPE = /^(video\/|application\/(vnd\.apple\.mpegurl|x-mpegurl|dash\+xml))/i;
const PLAYLIST_TYPE = /mpegurl|dash/i;
const SEGMENT = /\.(ts|m4s|aac|vtt|key)([?#]|$)|\/(seg|chunk|frag)[-_/]/i;
// Fragments that are useless on their own; the page address works for these sites.
const SKIP = /googlevideo\.com|ytimg\.com|video\.twimg\.com\/.*\/(aud|vid)\/|doubleclick|google-analytics/i;
const MIN_FILE = 5 * 1024 * 1024;
const MAX_PER_TAB = 30;

const bare = (url) => url.split(/[?#]/)[0];
const folder = (url) => bare(url).replace(/[^/]*$/, "");
let queue = Promise.resolve(); // requests arrive in bursts, writes must not overtake each other

function remember(tabId, stream) {
  queue = queue.then(async () => {
    const key = `tab_${tabId}`;
    const { [key]: list = [] } = await chrome.storage.session.get(key);
    if (list.some((s) => bare(s.url) === bare(stream.url))) return;
    // A player loads the master playlist and then its variants. The shortest name is the master.
    const sibling = stream.kind === "m3u8"
      ? list.findIndex((s) => s.kind === "m3u8" && folder(s.url) === folder(stream.url)) : -1;
    if (sibling < 0) list.push(stream);
    else if (bare(stream.url).length < bare(list[sibling].url).length) list[sibling] = stream;
    await chrome.storage.session.set({ [key]: list.slice(-MAX_PER_TAB) });
    badge(tabId, String(Math.min(list.length, MAX_PER_TAB)));
  }).catch(() => {});
}

const FILTER = { urls: ["http://*/*", "https://*/*"], types: ["xmlhttprequest", "media", "other"] };
const ignored = (d) => d.tabId < 0 || SEGMENT.test(d.url) || SKIP.test(d.url) || d.url.startsWith(SERVER);

chrome.webRequest.onBeforeRequest.addListener((d) => {
  const match = !ignored(d) && d.url.match(MEDIA_URL);
  if (match) remember(d.tabId, { url: d.url, kind: match[1].toLowerCase() });
}, FILTER);

chrome.webRequest.onResponseStarted.addListener((d) => {
  if (ignored(d)) return;
  const header = (name) => d.responseHeaders?.find((h) => h.name.toLowerCase() === name)?.value ?? "";
  const type = header("content-type");
  if (!MEDIA_TYPE.test(type)) return;
  if (PLAYLIST_TYPE.test(type)) {
    remember(d.tabId, { url: d.url, kind: /dash/i.test(type) ? "mpd" : "m3u8" });
  } else if (!(Number(header("content-length")) < MIN_FILE)) {
    remember(d.tabId, { url: d.url, kind: "mp4" });
  }
}, FILTER, ["responseHeaders"]);

chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (change.status !== "loading" || !change.url) return;
  chrome.storage.session.remove(`tab_${tabId}`);
  badge(tabId, "");
});
chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove(`tab_${tabId}`));

// ---- Handing finished files to the browser, so they end up in its own download list ----

let running = false;
let rerun = false;

async function round() {
  const reply = await call("/jobs");
  if (!reply.ok) return false;
  let active = false;
  for (const job of reply.jobs) {
    if (["queued", "downloading", "merging"].includes(job.state)) active = true;
    if (job.state !== "done") continue;
    const key = `given_${job.id}`;
    const { [key]: given } = await chrome.storage.session.get(key);
    if (given === undefined) {
      const options = { url: SERVER + job.file, conflictAction: "uniquify" };
      const id = await chrome.downloads.download({ ...options, filename: job.filename })
        .catch(() => chrome.downloads.download(options)) // the server suggests the name as well
        .catch(() => null);
      if (id === null) continue;
      await chrome.storage.session.set({ [key]: id });
      active = true;
      continue;
    }
    const [item] = await chrome.downloads.search({ id: given });
    if (item?.state === "in_progress") active = true;
    if (item?.state === "complete") await call("/delivered", { id: job.id, size: item.fileSize });
  }
  return active;
}

async function deliver() {
  rerun = true;
  if (running) return;
  running = true;
  chrome.alarms.create("deliver", { periodInMinutes: 0.5 }); // in case the worker is put to sleep
  while (rerun) {
    rerun = false;
    while (await round().catch(() => false)) await new Promise((r) => setTimeout(r, 1000));
  }
  running = false; // nothing may be awaited between the last check and this line
  chrome.alarms.clear("deliver");
}

chrome.alarms.onAlarm.addListener(deliver);
chrome.runtime.onStartup.addListener(deliver);
chrome.runtime.onMessage.addListener((message) => {
  if (message?.type === "watch") deliver();
  if (message?.type === "save") chrome.storage.session.remove(`given_${message.id}`).then(deliver);
});

// ---- Right click: page, link or video ----

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => chrome.contextMenus.create({
    id: "grab", title: chrome.i18n.getMessage("menu"), contexts: ["page", "link", "video"],
    documentUrlPatterns: ["http://*/*", "https://*/*"],
  }));
  deliver();
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const target = [info.linkUrl, info.srcUrl, info.pageUrl].find(webUrl);
  if (!target) return;
  const direct = target === info.srcUrl;
  const reply = await download(target, direct ? { page: info.pageUrl, title: tab?.title } : {});
  badge(tab?.id, reply.ok ? "↓" : "!", reply.ok ? undefined : "#b91c1c");
  if (reply.ok) deliver();
});
