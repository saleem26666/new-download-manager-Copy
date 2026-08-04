/**
 * IDM Clone – Content Script  v1.1
 *
 * Fixes:
 *  - YouTube SPA navigation handled via yt-navigate-finish event
 *  - Multiple fallback selectors + polling loop for title element
 *  - Hover badge on all <video> elements (any site)
 *  - File link bottom banner
 *  - Right-click context menu relay
 */

const IDM_SERVER = "http://localhost:6677";

const FILE_EXT_RE = /\.(zip|rar|7z|tar\.gz|tar|gz|bz2|xz|iso|img|mp4|mkv|avi|mov|webm|flv|mp3|flac|wav|aac|m4a|ogg|pdf|doc|docx|xls|xlsx|ppt|pptx|epub|exe|msi|apk|dmg|deb|rpm)(\?.*)?$/i;

const MEDIA_DOMAINS = [
  "youtube.com","youtu.be","facebook.com","fb.watch",
  "tiktok.com","instagram.com","twitter.com","x.com",
  "dailymotion.com","vimeo.com","twitch.tv",
  "reddit.com","v.redd.it","bilibili.com","rumble.com",
];

// ═══════════════════════════════════════════════════════════════════════
// Core: send download to Python app
//
// IMPORTANT: this goes through the background service worker
// (chrome.runtime.sendMessage) instead of fetch()-ing the local server
// directly. Content scripts cannot read chrome.cookies — only the
// background worker can — so a direct fetch() here sends the download
// with ZERO cookies. For YouTube that means requests look logged-out /
// bot-like to Google and frequently fail with "Error" in the app. Routing
// through background.js lets it attach the real browser cookies + Referer,
// which fixes the youtube_video/"Error" pattern for logged-in and
// age/bot-checked videos.
// ═══════════════════════════════════════════════════════════════════════

async function sendToIDM(url, quality = "best", filename = "") {
  try {
    const res = await chrome.runtime.sendMessage({
      action: "download",
      url,
      quality,
      filename,
      referer: location.href,
    });
    if (res && res.ok) { showToast("✅ Added to IDM Clone!", "success"); return true; }
    showToast("⚠ IDM Clone error. Restart the app.", "error");
    return false;
  } catch {
    showToast("⚠ IDM Clone is not running! Open it first.", "warning");
    return false;
  }
}

/** Best-effort real title for the current video, used as filename fallback
 *  so the download list shows the actual video name instead of
 *  "youtube_video" while the download is queued/erroring. */
function currentVideoTitle() {
  const el = findYTTitle();
  const raw = (el && el.textContent) || document.title || "video";
  return raw.replace(/\s*-\s*YouTube$/i, "").trim().replace(/[\\/:*?"<>|]/g, "_").slice(0, 150) || "video";
}

// ═══════════════════════════════════════════════════════════════════════
// Toast
// ═══════════════════════════════════════════════════════════════════════

function showToast(msg, type = "success") {
  document.querySelectorAll(".idm-toast").forEach(t => t.remove());
  const t = document.createElement("div");
  t.className = `idm-toast ${type}`;
  const icon = { success: "✅", error: "❌", warning: "⚠️" }[type] || "";
  t.innerHTML = `<span>${icon}</span><span>${msg}</span>`;
  document.body.appendChild(t);
  setTimeout(() => {
    t.style.animation = "idm-slide-out 0.3s ease forwards";
    setTimeout(() => t.remove(), 300);
  }, 3500);
}

// ═══════════════════════════════════════════════════════════════════════
// YouTube – inject bar below video title
// ═══════════════════════════════════════════════════════════════════════

// All selectors YouTube has used (current + older layouts)
const YT_TITLE_SELECTORS = [
  "ytd-watch-metadata h1",
  "ytd-watch-metadata h1 yt-formatted-string",
  "#above-the-fold #title h1",
  "#above-the-fold #title",
  "h1.ytd-watch-metadata",
  "#watch-header h1",
  "#title h1",
  ".ytd-video-primary-info-renderer h1",
  "#container h1.title",
];

function findYTTitle() {
  for (const sel of YT_TITLE_SELECTORS) {
    const el = document.querySelector(sel);
    if (el) return el;
  }
  return null;
}

function buildBar() {
  const bar = document.createElement("div");
  bar.id = "idm-clone-bar";
  bar.innerHTML = `
    <span class="idm-logo">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="#60a5fa" style="vertical-align:middle;margin-right:4px">
        <path d="M12 16l-6-6h4V4h4v6h4l-6 6zm-7 2h14v2H5v-2z"/>
      </svg>
      IDM Clone
    </span>
    <div class="idm-divider"></div>
    <button class="idm-btn idm-best"  data-q="best" title="Best available quality">⬇ Best</button>
    <button class="idm-btn"           data-q="1080p" title="1080p Full HD">1080p</button>
    <button class="idm-btn"           data-q="720p"  title="720p HD">720p</button>
    <button class="idm-btn"           data-q="480p"  title="480p SD">480p</button>
    <button class="idm-btn"           data-q="360p"  title="360p Low">360p</button>
    <div class="idm-divider"></div>
    <button class="idm-btn idm-mp3"   data-q="audio" title="Audio only / MP3">🎵 MP3</button>
    <span class="idm-status" id="idm-bar-status"></span>
  `;

  bar.querySelectorAll(".idm-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const s = bar.querySelector("#idm-bar-status");
      s.textContent = "Sending…"; s.className = "idm-status";
      const ext = btn.dataset.q === "audio" ? "m4a" : "mp4";
      const filename = `${currentVideoTitle()}.${ext}`;
      const ok = await sendToIDM(location.href, btn.dataset.q, filename);
      s.textContent = ok ? "✓ Added!" : "✗ App not running";
      s.className   = ok ? "idm-status" : "idm-status error";
      setTimeout(() => { s.textContent = ""; }, 4000);
    });
  });
  return bar;
}

function injectYTBar() {
  if (document.getElementById("idm-clone-bar")) return;
  if (!location.pathname.startsWith("/watch")) return;

  const titleEl = findYTTitle();
  if (!titleEl) return;

  const bar = buildBar();
  // Insert after the title's parent container
  const parent = titleEl.closest("ytd-watch-metadata, #above-the-fold, #container") || titleEl.parentElement;
  if (parent) {
    parent.insertBefore(bar, parent.firstChild);
  } else {
    titleEl.parentElement.insertBefore(bar, titleEl.nextSibling);
  }
}

// Poll until title appears (YouTube loads asynchronously)
function pollAndInject(maxMs = 8000) {
  if (document.getElementById("idm-clone-bar")) return;
  const start = Date.now();
  const id = setInterval(() => {
    if (document.getElementById("idm-clone-bar") || Date.now() - start > maxMs) {
      clearInterval(id); return;
    }
    if (location.pathname.startsWith("/watch")) injectYTBar();
  }, 500);
}

function initYouTube() {
  if (!location.hostname.includes("youtube.com")) return;

  // YouTube fires this custom event on every SPA navigation
  window.addEventListener("yt-navigate-finish", () => {
    // Small delay to let React render the new DOM
    setTimeout(() => {
      document.getElementById("idm-clone-bar")?.remove();
      pollAndInject();
    }, 800);
  });

  // Also try on popstate (back/forward)
  window.addEventListener("popstate", () => {
    setTimeout(() => {
      document.getElementById("idm-clone-bar")?.remove();
      pollAndInject();
    }, 1000);
  });

  // Initial page load
  if (location.pathname.startsWith("/watch")) {
    setTimeout(pollAndInject, 1000);
  }

  // MutationObserver as final fallback
  let lastUrl = location.href;
  new MutationObserver(() => {
    if (location.href !== lastUrl) {
      lastUrl = location.href;
      document.getElementById("idm-clone-bar")?.remove();
      setTimeout(pollAndInject, 800);
    }
  }).observe(document.body, { childList: true, subtree: true });
}

// ═══════════════════════════════════════════════════════════════════════
// Hover badge on <video> elements (all sites)
// ═══════════════════════════════════════════════════════════════════════

const taggedVideos = new WeakSet();

function addHoverBadge(video) {
  if (taggedVideos.has(video)) return;
  taggedVideos.add(video);

  const wrap = video.parentElement;
  if (!wrap) return;
  if (getComputedStyle(wrap).position === "static") wrap.style.position = "relative";

  const badge = document.createElement("div");
  badge.className = "idm-hover-badge";
  badge.innerHTML = `
    <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor">
      <path d="M12 16l-6-6h4V4h4v6h4l-6 6zm-7 2h14v2H5v-2z"/>
    </svg>
    IDM
  `;
  badge.style.display = "none";

  badge.addEventListener("click", async e => {
    e.stopPropagation(); e.preventDefault();
    badge.textContent = "…";
    const filename = `${currentVideoTitle()}.mp4`;
    const ok = await sendToIDM(location.href, "best", filename);
    badge.innerHTML = `
      <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor">
        <path d="M12 16l-6-6h4V4h4v6h4l-6 6zm-7 2h14v2H5v-2z"/>
      </svg>
      IDM
    `;
  });

  let timer;
  video.addEventListener("mouseenter", () => { clearTimeout(timer); badge.style.display = "flex"; });
  video.addEventListener("mouseleave", () => { timer = setTimeout(() => badge.style.display = "none", 600); });
  badge.addEventListener("mouseenter", () => clearTimeout(timer));
  badge.addEventListener("mouseleave", () => { timer = setTimeout(() => badge.style.display = "none", 600); });

  wrap.appendChild(badge);
}

function scanVideos() {
  document.querySelectorAll("video").forEach(addHoverBadge);
}

// ═══════════════════════════════════════════════════════════════════════
// File link interception
// ═══════════════════════════════════════════════════════════════════════

function showFileBanner(href, filename) {
  document.querySelectorAll(".idm-file-banner").forEach(b => b.remove());
  const banner = document.createElement("div");
  banner.className = "idm-file-banner";
  banner.innerHTML = `
    <svg width="16" height="16" viewBox="0 0 24 24" fill="#60a5fa" style="flex-shrink:0">
      <path d="M12 16l-6-6h4V4h4v6h4l-6 6zm-7 2h14v2H5v-2z"/>
    </svg>
    <span class="idm-filename">${filename}</span>
    <button class="idm-btn idm-best" id="idm-dl-yes">⬇ Download with IDM Clone</button>
    <button class="idm-btn"          id="idm-dl-browser">Open normally</button>
    <button class="idm-close"        id="idm-dl-close">✕</button>
  `;
  document.body.appendChild(banner);

  banner.querySelector("#idm-dl-yes").addEventListener("click", async () => {
    await sendToIDM(href, "best", filename); banner.remove();
  });
  banner.querySelector("#idm-dl-browser").addEventListener("click", () => {
    banner.remove(); window.location.href = href;
  });
  banner.querySelector("#idm-dl-close").addEventListener("click", () => {
    banner.remove(); window.location.href = href;
  });
}

document.addEventListener("click", e => {
  const a = e.target.closest("a[href]");
  if (!a) return;
  if (!FILE_EXT_RE.test(a.href)) return;
  e.preventDefault(); e.stopPropagation();
  showFileBanner(a.href, a.href.split("?")[0].split("/").pop() || "file");
}, true);

// ═══════════════════════════════════════════════════════════════════════
// Init
// ═══════════════════════════════════════════════════════════════════════

(function init() {
  const host = location.hostname;

  if (host.includes("youtube.com")) {
    initYouTube();
  }

  // Hover badge + video scan on all sites
  new MutationObserver(scanVideos).observe(document.body, { childList: true, subtree: true });
  scanVideos();
})();
