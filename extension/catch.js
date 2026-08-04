/**
 * IDM Clone – catch.js
 * Runs on ALL pages. Intercepts file download links before browser opens them.
 * Handles: Rapidgator, Nitroflare, sanet.st, direct file links, etc.
 */
(function () {
  const recent = new Set();

  const FILE_EXT = /\.(zip|rar|7z|gz|bz2|xz|tar|tgz|exe|msi|dmg|apk|iso|img|pdf|doc|docx|xls|xlsx|ppt|pptx|mp4|mkv|avi|mov|wmv|flv|webm|mp3|flac|wav|aac|ogg|m4a|epub|mobi)(?:$|\?|#)/i;

  // Video/streaming sites — never intercept their page links
  const VIDEO_SITES = /youtube\.com|youtu\.be|tiktok\.com|instagram\.com|twitter\.com|x\.com|facebook\.com|fb\.watch|vimeo\.com|dailymotion\.com|dai\.ly|twitch\.tv|reddit\.com|v\.redd\.it|bilibili\.com|rumble\.com|soundcloud\.com/i;

  // File-hoster "file info" pages (rapidgator.net/file/ID/name.html etc.) are
  // HTML landing pages, NOT the archive itself. Real Rapidgator/Nitroflare
  // downloads require a "Free/Premium Download" click (often with a
  // countdown/captcha) before the site hands out the real, temporary CDN
  // link. If we intercept the *link to that page* and send it straight to
  // the app, the app ends up trying to HTTP-download an HTML page — which
  // is exactly why downloads showed up named "download" and failed with
  // Error. So these links are intentionally NOT caught here; we let the
  // browser navigate there normally and catch the *real* download via the
  // hoster-page helper further below + background.js's chrome.downloads.onCreated.
  const HOSTER_FILE_PAGE_RE =
    /rapidgator\.net\/file\/|nitroflare\.com\/view\/|keep2share\.cc\/file\/|k2s\.cc\/file\/|uploaded\.net\/file\/|ddownload\.com\/[a-z0-9]+|1fichier\.com\/\?|turbobit\.net\/[a-z0-9]+/i;

  function looksLikeFile(href, text, el) {
    if (!href || /^(javascript:|mailto:|tel:|#)/i.test(href)) return false;
    // Never intercept video streaming site links — video-panel.js handles those
    if (VIDEO_SITES.test(href)) return false;
    if (/\/(login|auth|register|premium|payment|cart|checkout|signin|signup|account|watch|embed|shorts)/i.test(href)) return false;
    // Never intercept hoster "file info" page links — see HOSTER_FILE_PAGE_RE above
    if (HOSTER_FILE_PAGE_RE.test(href)) return false;
    // Direct file extensions
    if (FILE_EXT.test(href)) return true;
    if (/\.(zip|rar|7z|exe|msi|pdf|mp4|mkv)\.html?(?:$|\?|#)/i.test(href)) return true;
    // Download paths — but not generic /download/ on streaming sites
    if (/[?&](download|dl|getfile)=/i.test(href)) return true;
    if (el && el.hasAttribute && el.hasAttribute("download")) return true;
    // Link TEXT is filename (sanet.st style)
    if (text && FILE_EXT.test(text.trim())) return true;
    if (text && /\.(zip|rar|7z|exe|msi|iso|pdf|mp4|mkv)(?:$|\s)/i.test(text.trim())
        && /rapidgator|nitroflare|keep2share|k2s|ddownload|uploaded/i.test(href)) return true;
    return false;
  }

  function categoryFor(href, text) {
    const s = `${href || ""} ${text || ""}`;
    if (/\.(mp4|mkv|avi|mov|wmv|flv|webm|m4v)(?:$|\?)/i.test(s)) return "Video";
    if (/\.(mp3|flac|wav|aac|ogg|m4a)(?:$|\?)/i.test(s))         return "Music";
    if (/\.(pdf|doc|docx|xls|xlsx|ppt|pptx|epub)(?:$|\?)/i.test(s)) return "Documents";
    if (/\.(exe|msi|dmg|apk)(?:$|\?)/i.test(s))                   return "Programs";
    if (/rapidgator|nitroflare|keep2share|k2s\.cc|\/file\//i.test(href)) return "Compressed";
    return "Compressed";
  }

  function cleanName(raw) {
    let s = String(raw || "").trim().replace(/[<>:"|?*\/\\]/g, "_");
    try { if (/%[0-9a-f]{2}/i.test(s)) s = decodeURIComponent(s); } catch { /* */ }
    return s.replace(/\.html?$/i, "").slice(0, 160);
  }

  function fileNameFrom(href, text) {
    const t = (text || "").trim().replace(/\s+/g, " ");
    if (t && /\.[a-z0-9]{2,8}$/i.test(t) && t.length < 200 && !/^https?:/i.test(t)) return cleanName(t);
    try {
      const u = new URL(href);
      const parts = u.pathname.split("/").filter(Boolean);
      for (let i = parts.length - 1; i >= 0; i--) {
        const p = cleanName(parts[i] || "").replace(/\.html?$/i, "");
        if (p && /\.[a-z0-9]{2,8}$/i.test(p) && !/^(file|download|view)$/i.test(p)) return p;
      }
    } catch { /* */ }
    return "download";
  }

  function showBanner(href, name, category) {
    document.querySelectorAll(".idm-file-banner").forEach(b => b.remove());
    const banner = document.createElement("div");
    banner.className = "idm-file-banner";
    banner.innerHTML = `
      <svg width="18" height="18" viewBox="0 0 24 24" fill="#60a5fa" style="flex-shrink:0">
        <path d="M12 16l-6-6h4V4h4v6h4l-6 6zm-7 2h14v2H5v-2z"/>
      </svg>
      <span class="idm-filename">${name.slice(0, 60)}</span>
      <button class="idm-btn idm-best" id="idm-catch-yes">⬇ Download with IDM Clone</button>
      <button class="idm-btn"          id="idm-catch-browser">Browser</button>
      <button class="idm-close"        id="idm-catch-close">✕</button>
    `;
    document.body.appendChild(banner);

    banner.querySelector("#idm-catch-yes").addEventListener("click", () => {
      chrome.runtime.sendMessage({
        action: "download", url: href,
        filename: name, category,
        referer: location.href,
      });
      banner.remove();
    });
    banner.querySelector("#idm-catch-browser").addEventListener("click", () => {
      banner.remove();
      // Let browser handle normally
      const a = document.createElement("a");
      a.href = href; a.target = "_blank"; a.rel = "noopener";
      document.body.appendChild(a); a.click(); a.remove();
    });
    banner.querySelector("#idm-catch-close").addEventListener("click", () => banner.remove());

    setTimeout(() => banner?.remove(), 20000);
  }

  document.addEventListener("click", (e) => {
    const a = e.target && e.target.closest && e.target.closest("a[href]");
    if (!a) return;
    const href = a.href;
    const text = (a.getAttribute("download") || a.innerText || a.title || "").trim();
    if (!looksLikeFile(href, text, a)) return;
    if (recent.has(href)) return;
    recent.add(href); setTimeout(() => recent.delete(href), 8000);

    e.preventDefault(); e.stopPropagation();

    const name     = fileNameFrom(href, text);
    const category = categoryFor(href, text);
    showBanner(href, name, category);
  }, true);

  // ═══════════════════════════════════════════════════════════════════
  // Hoster "file info" page helper (rapidgator.net/file/... etc.)
  //
  // We don't intercept links TO this page (see HOSTER_FILE_PAGE_RE), so
  // once the user lands here we help them trigger the site's own real
  // "Free/Premium Download" button. That click makes the browser start a
  // genuine file download from the hoster's CDN, which background.js's
  // chrome.downloads.onCreated then catches with the correct name +
  // cookies + referrer — instead of us guessing/HTTP-downloading the HTML
  // page itself.
  // ═══════════════════════════════════════════════════════════════════

  function scrapeHosterFileName() {
    const selectors = [
      ".file-descr a", "#page_container .btm", "div.file-info a",
      "[class*='file-name']", "[class*='filename']", "h1",
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      const t = (el && (el.getAttribute("title") || el.textContent) || "").trim();
      if (t && /\.[a-z0-9]{2,8}$/i.test(t) && t.length < 200) return cleanName(t);
    }
    const title = (document.title || "").replace(/^Download\s+file\s+/i, "").replace(/\s*[-|].*$/, "").trim();
    if (title && /\.[a-z0-9]{2,8}$/i.test(title)) return cleanName(title);
    return fileNameFrom(location.href, "");
  }

  function tryAutoClickDownload() {
    const texts = [/^(download|slow download|free download)$/i, /premium download/i];
    const nodes = [...document.querySelectorAll("a,button,input[type=button],input[type=submit]")];
    for (const el of nodes) {
      const t = (el.innerText || el.value || el.getAttribute("title") || "").trim();
      if (!t || t.length > 40) continue;
      if (!texts.some((re) => re.test(t))) continue;
      if (/login|register|premium\s*only|buy/i.test(t)) continue;
      try {
        el.click();
        return true;
      } catch { /* */ }
    }
    return false;
  }

  function rememberHosterName(name) {
    if (!name || /^(download|file)$/i.test(name)) return;
    try {
      chrome.storage.local.set({ lastHosterName: name, lastHosterAt: Date.now() });
    } catch { /* */ }
    try {
      chrome.runtime.sendMessage({ action: "remember_hoster_name", name });
    } catch { /* */ }
  }

  function showHosterBar() {
    if (document.getElementById("idm-hoster-bar")) return;
    const name = scrapeHosterFileName() || "download";
    rememberHosterName(name);

    const bar = document.createElement("div");
    bar.id = "idm-hoster-bar";
    bar.style.cssText =
      "position:fixed;z-index:2147483646;top:0;left:0;right:0;background:#1b5e20;color:#fff;" +
      "padding:8px 12px;font:13px Tahoma,sans-serif;display:flex;gap:10px;align-items:center;" +
      "box-shadow:0 2px 8px rgba(0,0,0,.3);";
    bar.innerHTML =
      "<b>IDM Clone</b><span style='opacity:.9;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:45vw'>" +
      name.replace(/</g, "&lt;") + "</span>" +
      "<button id='idm-hoster-dl' type='button' style='margin-left:auto;padding:4px 12px;cursor:pointer;border:1px solid #fff;background:#fff;color:#1b5e20;font-weight:700;'>Download with IDM Clone</button>" +
      "<button id='idm-hoster-x' type='button' style='padding:4px 8px;cursor:pointer;border:1px solid #fff;background:transparent;color:#fff;'>×</button>";
    document.documentElement.appendChild(bar);
    document.getElementById("idm-hoster-x").onclick = () => bar.remove();
    document.getElementById("idm-hoster-dl").onclick = () => {
      if (tryAutoClickDownload()) {
        bar.querySelector("span").textContent = "Clicked Download — IDM Clone will catch the real file…";
      } else {
        bar.querySelector("span").textContent = "Click the site's own Download button — IDM Clone will catch it.";
      }
    };
  }

  if (HOSTER_FILE_PAGE_RE.test(location.href)) {
    showHosterBar();
    // Best-effort auto click, same as the site's own free-download flow —
    // gives the user the IDM-style "it just works" experience while still
    // letting the browser generate the real, session-valid CDN link.
    setTimeout(() => tryAutoClickDownload(), 1200);
  }
})();
