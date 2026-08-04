/**
 * IDM Clone – Popup Script
 */

const IDM_SERVER = "http://localhost:6677";

// ── Helpers ─────────────────────────────────────────────────────────────

async function ping() {
  try {
    const r = await fetch(`${IDM_SERVER}/ping`, { signal: AbortSignal.timeout(2000) });
    return r.ok;
  } catch { return false; }
}

async function fetchDownloads() {
  try {
    const r = await fetch(`${IDM_SERVER}/downloads`, { signal: AbortSignal.timeout(3000) });
    if (r.ok) return (await r.json()).downloads || [];
  } catch {}
  return [];
}

function fmtSpeed(bps) {
  if (!bps || bps <= 0) return "—";
  if (bps < 1024)       return `${bps} B/s`;
  if (bps < 1048576)    return `${(bps/1024).toFixed(1)} KB/s`;
  return `${(bps/1048576).toFixed(1)} MB/s`;
}

function fmtEta(s) {
  if (!s || s <= 0) return "";
  if (s < 60) return `${s}s left`;
  const m = Math.floor(s / 60), sec = s % 60;
  return `${m}m ${sec}s left`;
}

// ── Status dot ──────────────────────────────────────────────────────────

async function updateStatusDot() {
  const dot = document.getElementById("status-dot");
  const ok  = await ping();
  dot.className = `status-dot ${ok ? "online" : "offline"}`;
  dot.title     = ok ? "IDM Clone is running" : "IDM Clone is not running — open the app";
}

// ── Current tab URL ─────────────────────────────────────────────────────

function getCurrentTabUrl(cb) {
  chrome.tabs.query({ active: true, currentWindow: true }, tabs => {
    cb(tabs[0]?.url || "");
  });
}

// ── Downloads list ──────────────────────────────────────────────────────

function renderDownloads(items) {
  const container = document.getElementById("downloads-list");
  if (!items.length) {
    container.innerHTML = `<div class="empty-msg">No downloads yet</div>`;
    return;
  }
  container.innerHTML = items.map(d => `
    <div class="dl-item">
      <div class="dl-name">${d.filename}</div>
      <div class="dl-bar-wrap">
        <div class="dl-bar" style="width:${d.progress}%"></div>
      </div>
      <div class="dl-meta">
        <span class="status-badge ${d.status}">${d.status}</span>
        <span>${d.progress}%  ${fmtSpeed(d.speed)}  ${fmtEta(d.eta)}</span>
      </div>
    </div>
  `).join("");
}

// ── Init ────────────────────────────────────────────────────────────────

async function init() {
  // Status + downloads
  updateStatusDot();
  const downloads = await fetchDownloads();
  renderDownloads(downloads);

  // Current tab URL
  getCurrentTabUrl(url => {
    const el = document.getElementById("current-url");
    el.textContent = url.length > 55 ? url.slice(0, 52) + "…" : url;
    el.title = url;
  });

  // Quality buttons
  document.querySelectorAll(".q-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const statusEl = document.getElementById("send-status");
      statusEl.textContent = "Sending…";
      getCurrentTabUrl(async url => {
        const ok = await chrome.runtime.sendMessage({
          action: "download",
          url,
          quality: btn.dataset.q,
        });
        statusEl.textContent = ok?.ok ? "✅ Added to IDM Clone!" : "⚠ Failed — is app running?";
        statusEl.style.color = ok?.ok ? "#4ade80" : "#f87171";
        // Refresh list
        const dl = await fetchDownloads();
        renderDownloads(dl);
      });
    });
  });

  // Refresh
  document.getElementById("refresh-btn").addEventListener("click", async () => {
    updateStatusDot();
    const dl = await fetchDownloads();
    renderDownloads(dl);
  });

  // Open app button (just shows a hint)
  document.getElementById("open-app-btn").addEventListener("click", () => {
    chrome.runtime.sendMessage({ action: "ping" });
    window.close();
  });
}

document.addEventListener("DOMContentLoaded", init);
