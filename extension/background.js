/**
 * IDM Clone – Background Service Worker v2.0
 *
 * Real IDM-style features:
 *  1. chrome.downloads.onCreated → intercept ALL file downloads automatically
 *  2. chrome.webRequest.onBeforeRequest → sniff media streams (YouTube streams etc.)
 *  3. Right-click context menus
 *  4. Message relay from content/popup scripts
 */

const IDM = "http://127.0.0.1:6677";

// ── Keep service worker alive ──────────────────────────────────────────
try {
  chrome.alarms.create("idm-keepalive", { periodInMinutes: 1 });
  chrome.alarms.onAlarm.addListener(() => fetch(IDM + "/ping").catch(() => {}));
} catch { /* */ }

// ── File extensions to intercept ──────────────────────────────────────
const FILE_EXT_RE = /\.(zip|rar|7z|gz|bz2|xz|tar|tgz|exe|msi|dmg|apk|iso|img|pdf|doc|docx|xls|xlsx|ppt|pptx|mp4|mkv|avi|mov|wmv|flv|webm|m4v|mp3|flac|wav|aac|ogg|m4a|epub|mobi)(?:$|\?|#)/i;

// ── Media stream detection (IDM-style) ────────────────────────────────
const MEDIA_RE   = /(?:\.m3u8|\.mpd|\.mp4|\.m4[av]|\.webm|\.mkv|googlevideo\.com\/|videoplayback\?|\/video\/|mime=video)/i;
const SKIP_RE    = /(?:favicon|sprite|thumbnail|storyboard|\.jpg|\.jpeg|\.png|\.gif|\.webp|\.svg|\.css(?:\?|$)|\.js(?:\?|$))/i;

// ── Helpers ───────────────────────────────────────────────────────────

const notifMap = new Map(); // notifId → tabId or url

function notify(title, message, url = "") {
  const id = "idm-" + Date.now();
  if (url) notifMap.set(id, url);
  try {
    chrome.notifications.create(id, {
      type: "basic", iconUrl: "icons/icon48.png",
      title: title || "IDM Clone", message: String(message || "").slice(0, 120),
    });
    setTimeout(() => notifMap.delete(id), 30000);
  } catch { /* */ }
}

// Clicking the notification focuses / opens the IDM Clone app window
chrome.notifications.onClicked.addListener((id) => {
  chrome.notifications.clear(id);
  // Open app in a new tab as fallback indicator
  chrome.tabs.query({ active: true, currentWindow: true }, () => {
    // Send message to any content script, or just open downloads page
    chrome.tabs.create({ url: "http://localhost:6677/downloads", active: false })
      .catch(() => {});
  });
});

async function getCookies(url) {
  try {
    const u = new URL(url);
    const map = new Map();
    const add = (list) => {
      for (const c of list || []) {
        if (c && c.name) map.set(c.name + "@" + (c.domain || ""), c);
      }
    };
    add(await chrome.cookies.getAll({ url: u.origin + "/" }));
    // Also get domain-wide cookies
    const parts = u.hostname.split(".");
    for (let i = 0; i < parts.length - 1; i++) {
      const d = parts.slice(i).join(".");
      if (d.split(".").length < 2) continue;
      add(await chrome.cookies.getAll({ domain: "." + d }));
    }
    return [...map.values()].map(c => ({
      name: c.name, value: c.value, domain: c.domain,
      path: c.path || "/", secure: !!c.secure,
    }));
  } catch { return []; }
}

function cookieHeader(cookies) {
  return (cookies || []).map(c => `${c.name}=${c.value}`).join("; ");
}

function classifyFile(name, url, mime) {
  const s = `${name || ""} ${url || ""}`;
  if (/video\//i.test(mime || "") || /\.(mp4|mkv|avi|mov|webm|m4v)(?:$|\?)/i.test(s)) return "Video";
  if (/audio\//i.test(mime || "") || /\.(mp3|flac|wav|aac|ogg|m4a)(?:$|\?)/i.test(s)) return "Music";
  if (/\.(pdf|doc|docx|xls|xlsx|ppt|pptx|txt|csv|epub)(?:$|\?)/i.test(s)) return "Documents";
  if (/\.(exe|msi|dmg|apk)(?:$|\?)/i.test(s)) return "Programs";
  if (/\.(zip|rar|7z|gz|bz2|xz|tar|iso|img)(?:$|\?)/i.test(s)) return "Compressed";
  if (/rapidgator|nitroflare|keep2share|k2s\.cc|\/file\/|\/download\//i.test(url || "")) return "Compressed";
  return "General";
}

function fileNameFrom(url, fallbackName) {
  try {
    const u = new URL(url);
    const parts = u.pathname.split("/").filter(Boolean);
    for (let i = parts.length - 1; i >= 0; i--) {
      let p = decodeURIComponent(parts[i] || "").replace(/\.html?$/i, "");
      // Rapidgator file pages: /file/<id>/<Real.Name.rar>.html
      if (p && /\.[a-z0-9]{2,8}$/i.test(p) && !/^(file|download|view|index)$/i.test(p)) return p;
    }
  } catch { /* */ }
  return fallbackName || "download";
}

function isGenericName(name) {
  const n = String(name || "").replace(/\\/g, "/").split("/").pop().trim();
  return !n || /^(download|file|unknown)(\.|$)/i.test(n) || /^[0-9a-f-]{8,}$/i.test(n);
}

async function resolveDownloadName(item, url) {
  let name = (item.filename || "").replace(/\\/g, "/").split("/").pop() || "";

  // Prefer name scraped from Rapidgator/hoster file page (no delay needed)
  if (isGenericName(name)) {
    try {
      const stored = await chrome.storage.local.get(["lastHosterName", "lastHosterAt"]);
      if (stored.lastHosterName && Date.now() - (stored.lastHosterAt || 0) < 180000) {
        name = stored.lastHosterName;
      }
    } catch { /* */ }
  }

  // Chrome may fill a better name shortly after onCreated — only wait for non-hosters
  const isHoster = /rapidgator|nitroflare|keep2share|k2s\.cc|uploaded\.net|ddownload/i.test(url);
  if (isGenericName(name) && item.id != null && !isHoster) {
    await new Promise((r) => setTimeout(r, 250));
    try {
      const [fresh] = await chrome.downloads.search({ id: item.id });
      if (fresh && fresh.filename) {
        name = fresh.filename.replace(/\\/g, "/").split("/").pop() || name;
      }
    } catch { /* */ }
  }

  if (isGenericName(name)) name = fileNameFrom(url, name);

  const referer = item.referrer || "";
  if (isGenericName(name) && referer) name = fileNameFrom(referer, name);

  // Last resort: active tab URL (Rapidgator file page with real name in path)
  if (isGenericName(name)) {
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab && tab.url) name = fileNameFrom(tab.url, name);
    } catch { /* */ }
  }

  if (isGenericName(name) && item.mime) {
    const ext =
      /android\.package|apk/i.test(item.mime) ? ".apk" :
      /zip/i.test(item.mime) ? ".zip" :
      /rar|x-rar/i.test(item.mime) ? ".rar" :
      /7z/i.test(item.mime) ? ".7z" :
      /pdf/i.test(item.mime) ? ".pdf" :
      /mp4|video/i.test(item.mime) ? ".mp4" : "";
    if (ext) name = `download${ext}`;
  }

  return name || "download";
}

async function resolveReferer(item) {
  if (item.referrer) return item.referrer;
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab && tab.url && /^https?:/i.test(tab.url)) return tab.url;
  } catch { /* */ }
  return "";
}

async function sendToIDM(url, opts = {}) {
  const cookies = opts.cookies || await getCookies(url);
  const cookieStr = cookieHeader(cookies);
  try {
    const r = await fetch(`${IDM}/download`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url,
        quality:   opts.quality   || "best",
        format_id: opts.format_id || "",
        filename:  opts.filename  || "",
        category:  opts.category  || "General",
        referer:   opts.referer   || "",
        cookies:   cookieStr,
      }),
    });
    return r.ok;
  } catch { return false; }
}

// ── Media stream memory (IDM-style browser sniff) ─────────────────────
const mediaMap = new Map(); // tabId → [{url,itag,height,ext,progressive,label,size}]

function rememberMedia(url, tabId, pageUrl) {
  if (!url || SKIP_RE.test(url) || !MEDIA_RE.test(url)) return;
  if (/^(blob:|data:|chrome:|edge:)/i.test(url)) return;
  if (!mediaMap.has(tabId)) mediaMap.set(tabId, []);
  const list = mediaMap.get(tabId);
  if (list.some(m => m.url === url)) return;
  list.unshift({ url, pageUrl: pageUrl || "", at: Date.now() });
  if (list.length > 80) list.pop();
}

// ── Install: context menus ─────────────────────────────────────────────
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "idm-link",  title: "⬇ Download link with IDM Clone",          contexts: ["link"] });
    chrome.contextMenus.create({ id: "idm-video", title: "⬇ Download video with IDM Clone",          contexts: ["video", "audio"] });
    chrome.contextMenus.create({ id: "idm-page",  title: "⬇ Download this page's media (IDM Clone)", contexts: ["page"] });
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = info.linkUrl || info.srcUrl || tab?.url || "";
  if (!url) return;
  const ok = await sendToIDM(url, { referer: tab?.url || "" });
  notify("IDM Clone", ok ? `Added: ${url.split("/").pop().slice(0,50)}` : "App not running — open IDM Clone first");
});

// ── Message from content scripts / popup ──────────────────────────────
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    try {
      if (msg.action === "ping") {
        const r = await fetch(`${IDM}/ping`).catch(() => null);
        reply({ ok: r?.ok || false });
        return;
      }
      if (msg.action === "remember_hoster_name") {
        const n = String(msg.name || "").trim();
        if (n && !isGenericName(n)) {
          await chrome.storage.local.set({ lastHosterName: n, lastHosterAt: Date.now() });
        }
        reply({ ok: true });
        return;
      }
      if (msg.action === "download") {
        const ok = await sendToIDM(msg.url, {
          quality: msg.quality, format_id: msg.format_id,
          filename: msg.filename, referer: msg.referer || sender.url || "",
          category: msg.category,
        });
        reply({ ok });
        return;
      }
      if (msg.action === "get_downloads") {
        const r = await fetch(`${IDM}/downloads`).catch(() => null);
        const data = r?.ok ? await r.json() : { downloads: [] };
        reply(data);
        return;
      }
      if (msg.action === "get_media") {
        const tabId = sender.tab?.id || msg.tabId || 0;
        reply({ streams: mediaMap.get(tabId) || [] });
        return;
      }
      reply({ ok: false, error: "unknown action" });
    } catch (e) {
      reply({ ok: false, error: e.message });
    }
  })();
  return true;
});

// ── CORE: Intercept ALL browser downloads (real IDM behavior) ─────────
const recentCatch = new Set();

if (chrome.downloads && chrome.downloads.onCreated) {
  chrome.downloads.onCreated.addListener(async (item) => {
    try {
      const url = item.finalUrl || item.url || "";
      if (!url || /^(blob:|data:|chrome:|edge:|about:)/i.test(url)) return;

      // Skip text/html/script MIME types
      if (item.mime && /text\/html|text\/plain|application\/json|text\/css|application\/javascript/i.test(item.mime)) return;

      // Skip video streaming site page URLs — not actual file downloads
      if (/youtube\.com\/(watch|shorts|embed)|youtu\.be\/|tiktok\.com|instagram\.com\/(reel|p\/)|twitter\.com|x\.com\/.*\/status/i.test(url)) return;

      // Determine if this is a real file download
      const hintName = (item.filename || "").replace(/\\/g, "/").split("/").pop() || "";
      const isFile = FILE_EXT_RE.test(url) || FILE_EXT_RE.test(hintName)
        || (item.mime && /^(application|video|audio)\//i.test(item.mime) && !/javascript|json|xml/i.test(item.mime))
        || item.fileSize > 100000
        || /\/download\/|\/file\//i.test(url)
        || /rapidgator|nitroflare|keep2share|k2s\.cc|uploaded\.net|ddownload/i.test(url);

      if (!isFile) return;
      if (recentCatch.has(url)) return;
      recentCatch.add(url); setTimeout(() => recentCatch.delete(url), 10000);

      // Cancel Chrome immediately — hoster CDN links are often one-shot
      try { await chrome.downloads.cancel(item.id); } catch { /* */ }
      try { await chrome.downloads.erase({ id: item.id }); } catch { /* */ }

      // Resolve filename (Chrome/Rapidgator often start as generic "download")
      let name = await resolveDownloadName(item, url);
      const referer = await resolveReferer(item);
      if (isGenericName(name) && referer) {
        name = fileNameFrom(referer, name);
      }
      if (!name) name = "download";

      const category = classifyFile(name, url, item.mime || "");

      // Always send the actual download URL with browser cookies — like real IDM.
      // HTTP downloader uses cookies for auth (Rapidgator Premium, Nitroflare etc.)
      const cookies = await getCookies(url);
      // Also get cookies from the file page (referer) for file hosters
      if (referer) {
        const moreCookies = await getCookies(referer);
        const existing = new Set(cookies.map(c => c.name + "@" + c.domain));
        for (const c of moreCookies) {
          if (!existing.has(c.name + "@" + c.domain)) cookies.push(c);
        }
      }
      const ok = await sendToIDM(url, { filename: name, category, referer, cookies });
      notify(
        "IDM Clone",
        ok ? `⬇ Caught: ${name.slice(0, 60)}` : "⚠ App not running! Open IDM Clone first.",
        url
      );
    } catch (e) {
      notify("IDM Clone", "Error: " + (e.message || "unknown").slice(0, 80));
    }
  });
}

// ── IDM-style media sniffing via webRequest ───────────────────────────
if (chrome.webRequest && chrome.webRequest.onBeforeRequest) {
  chrome.webRequest.onBeforeRequest.addListener(
    async (details) => {
      if (details.tabId < 0) return;
      try {
        let pageUrl = "";
        try { const t = await chrome.tabs.get(details.tabId); pageUrl = t.url || ""; } catch { /* */ }
        rememberMedia(details.url, details.tabId, pageUrl);
      } catch { /* */ }
    },
    { urls: ["<all_urls>"], types: ["media", "xmlhttprequest", "other"] }
  );
}
