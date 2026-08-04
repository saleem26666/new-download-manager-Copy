"""
YouTubeWorker – yt-dlp based QThread downloader.

Key design decisions
--------------------
• ffmpeg-safe: auto-detects ffmpeg; falls back to pre-merged formats if absent.
• format_id support: caller can pass an explicit yt-dlp format_id (from
  FormatSelectorDialog) or a quality preset string.
• Pause  = stop the yt-dlp download (partial file preserved on disk).
• Resume = restart with continuedl:True (yt-dlp resumes from byte offset).
• yt-dlp version-safe: every yt-dlp call is inside try/except.
"""

import os
import re
import shutil
import sys
import threading
import time
from typing import Optional

from PyQt6.QtCore import QThread, pyqtSignal

try:
    import yt_dlp
    YT_DLP_AVAILABLE = True
except ImportError:
    YT_DLP_AVAILABLE = False

# ── Supported sites ────────────────────────────────────────────────────
MEDIA_DOMAINS = (
    # Video streaming only — file hosters use HTTP downloader with cookies
    "youtube.com", "youtu.be", "youtube-nocookie.com",
    "m.youtube.com", "music.youtube.com", "shorts.youtube.com",
    "facebook.com", "fb.watch", "fb.com",
    "tiktok.com", "vm.tiktok.com",
    "instagram.com",
    "twitter.com", "x.com", "t.co",
    "dailymotion.com", "dai.ly",
    "vimeo.com",
    "twitch.tv",
    "reddit.com", "v.redd.it",
    "bilibili.com",
    "rumble.com",
    "soundcloud.com",
)

# File hosters that need Chrome cookies for Premium access
FILE_HOSTERS = (
    "rapidgator.net", "nitroflare.com", "keep2share.cc", "k2s.cc",
    "uploaded.net", "uploaded.to", "ddownload.com", "1fichier.com",
    "turbobit.net", "hitfile.net",
)

def is_media_url(url: str) -> bool:
    """True for any URL that yt-dlp can handle (YouTube, TikTok, FB, file hosters etc.)."""
    low = url.lower()
    return any(d in low for d in MEDIA_DOMAINS)

def is_file_hoster(url: str) -> bool:
    """True for premium file hosting sites (Rapidgator, Nitroflare etc.)."""
    low = url.lower()
    return any(d in low for d in FILE_HOSTERS)

def is_youtube_url(url: str) -> bool:
    yt = ("youtube.com", "youtu.be", "youtube-nocookie.com",
          "m.youtube.com", "music.youtube.com", "shorts.youtube.com")
    return any(d in url.lower() for d in yt)

# ── ffmpeg detection (PATH + portable ~/.idm_clone/ffmpeg) ─────────────

from core.ffmpeg_helper import has_ffmpeg, ffmpeg_location  # noqa: E402


def safe_format_string(format_id: str, quality: str, ffmpeg: bool) -> str:
    """
    Resolve the format yt-dlp should request.

    If a merge format (contains '+') was stored but ffmpeg is missing,
    downgrade to a pre-merged format so the download still works.
    """
    if format_id:
        if "+" in format_id and not ffmpeg:
            return build_format_string(quality or "best", False)
        return format_id
    return build_format_string(quality or "best", ffmpeg)


# ── Format helpers ─────────────────────────────────────────────────────

def build_format_string(quality: str, ffmpeg: bool) -> str:
    """
    Return a yt-dlp format string based on quality preset and ffmpeg availability.

    Without ffmpeg YouTube only provides pre-merged streams up to ~720p.
    We NEVER use '+' (merge) notation when ffmpeg is absent to avoid the
    "merging of multiple formats but ffmpeg is not installed" error.
    """
    if ffmpeg:
        return {
            "best":  "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
            "1080p": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]",
            "720p":  "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/best[height<=720]",
            "480p":  "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480][ext=mp4]/best[height<=480]",
            "360p":  "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/best[height<=360][ext=mp4]/best[height<=360]",
            "audio": "bestaudio[ext=m4a]/bestaudio",
        }.get(quality, "bestvideo+bestaudio/best[ext=mp4]/best")
    else:
        # Pre-merged / progressive only — no ffmpeg required.
        # Include itag 18 so Android-client sessions still resolve a file.
        return {
            "best":  "best[ext=mp4]/best[ext=webm]/18/best",
            "1080p": "best[height<=1080][ext=mp4]/best[height<=1080]/18/best",
            "720p":  "best[height<=720][ext=mp4]/best[height<=720]/18/best",
            "480p":  "best[height<=480][ext=mp4]/best[height<=480]/18/best",
            "360p":  "best[height<=360][ext=mp4]/18/best[height<=360]/best",
            "audio": "bestaudio[ext=m4a]/bestaudio/best",
        }.get(quality, "best[ext=mp4]/18/best")


# Fallbacks tried when the requested format is missing on a video.
# Format 18 = progressive 360p MP4 from the Android client — often the only
# downloadable format when YouTube's web clients are SABR-only / bot-checked.
_FORMAT_FALLBACKS = (
    "best[ext=mp4]/best[ext=webm]/best",
    "best[height<=720]/18/best",
    "18/best",
    "best",
)


# ── Info fetcher (called from threads) ────────────────────────────────

def fetch_media_info(url: str) -> dict:
    """Return {title, duration, filesize, uploader, formats}. Raises on error."""
    if not YT_DLP_AVAILABLE:
        raise RuntimeError("yt-dlp is not installed. Run: pip install yt-dlp")
    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return {
        "title":    info.get("title", ""),
        "duration": info.get("duration", 0),
        "filesize": info.get("filesize") or info.get("filesize_approx") or 0,
        "uploader": info.get("uploader", ""),
        "thumbnail": info.get("thumbnail", ""),
        "formats":  info.get("formats", []),
    }

# alias kept for backward compat
fetch_youtube_info = fetch_media_info


# ── Worker QThread ─────────────────────────────────────────────────────

class YouTubeWorker(QThread):
    progress_updated  = pyqtSignal(int, int, float, int, int)
    status_changed    = pyqtSignal(int, str)
    error_occurred    = pyqtSignal(int, str)
    download_complete = pyqtSignal(int)
    filename_resolved = pyqtSignal(int, str)

    def __init__(
        self,
        download_id: int,
        url: str,
        save_path: str,
        quality: str = "best",
        format_id: str = "",
        speed_limit_kbps: int = 0,
        extract_audio: bool = False,
        extra_headers: dict = None,
        parent=None,
    ):
        super().__init__(parent)
        self.download_id      = download_id
        self.url              = url
        self.save_path        = save_path
        self.quality          = quality
        self.format_id        = format_id
        self.speed_limit_kbps = speed_limit_kbps
        self.extract_audio    = extract_audio
        self.extra_headers    = extra_headers or {}

        self._stop_event  = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._paused = False

    # ── Control ────────────────────────────────────────────────────────

    def pause(self) -> None:
        self._paused = True
        self._stop_event.set()
        self._pause_event.clear()
        self.status_changed.emit(self.download_id, "paused")

    def resume(self) -> None:
        self._paused = False
        self._stop_event.clear()
        self._pause_event.set()

    def stop(self) -> None:
        self._paused = False
        self._stop_event.set()
        self._pause_event.set()

    # ── Run ────────────────────────────────────────────────────────────

    def run(self) -> None:
        if not YT_DLP_AVAILABLE:
            self.error_occurred.emit(self.download_id,
                "yt-dlp not installed. Run: pip install yt-dlp")
            self.status_changed.emit(self.download_id, "error")
            return

        self.status_changed.emit(self.download_id, "downloading")
        ffmpeg = has_ffmpeg()

        # Resolve format — never request a merge ('+') without ffmpeg
        if self.extract_audio and not self.format_id:
            fmt = "bestaudio[ext=m4a]/bestaudio/best"
        else:
            fmt = safe_format_string(self.format_id, self.quality, ffmpeg)

        # Build ordered format chain: requested -> safe fallbacks
        format_chain = [fmt]
        for fb in _FORMAT_FALLBACKS:
            if fb not in format_chain:
                format_chain.append(fb)

        _cookie_file = self._write_cookie_file()
        last_err = ""

        # Pass A: no cookies + android-first (most reliable for public videos —
        # android client often breaks when a cookiefile is attached).
        # Pass B: with cookies (age-restricted / logged-in web formats).
        cookie_passes = [None]
        if _cookie_file:
            cookie_passes.append(_cookie_file)

        try:
            for cookies_for_pass in cookie_passes:
                for try_fmt in format_chain:
                    if self._stop_event.is_set():
                        if not self._paused:
                            self.status_changed.emit(self.download_id, "stopped")
                        return

                    ydl_opts = self._base_ydl_opts(try_fmt, ffmpeg, cookies_for_pass)

                    for attempt in range(1, 3):
                        if self._stop_event.is_set():
                            if not self._paused:
                                self.status_changed.emit(self.download_id, "stopped")
                            return
                        try:
                            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                                ydl.download([self.url])

                            if not self._stop_event.is_set():
                                self.status_changed.emit(self.download_id, "completed")
                                self.download_complete.emit(self.download_id)
                            elif not self._paused:
                                self.status_changed.emit(self.download_id, "stopped")
                            return

                        except Exception as exc:  # noqa: BLE001
                            last_err = str(exc)
                            if self._stop_event.is_set():
                                if not self._paused:
                                    self.status_changed.emit(self.download_id, "stopped")
                                return

                            err_l = last_err.lower()
                            if "ffmpeg" in err_l and not ffmpeg:
                                break
                            if "requested format is not available" in err_l:
                                break
                            if attempt < 2:
                                time.sleep(1.5)
                                self.status_changed.emit(self.download_id, "downloading")
                                continue
                            break

            msg = re.sub(r"\x1b\[[0-9;]*m", "", last_err or "Download failed")
            low = msg.lower()
            if "not a bot" in low or "sign in to confirm" in low:
                msg = (
                    "YouTube bot-check: cookies missing/invalid. "
                    "Stay logged into YouTube in Chrome, reload the extension, "
                    "then download again from the video page."
                )
            elif "requested format is not available" in low or "no downloadable format" in low:
                msg = (
                    "YouTube: no downloadable format (SABR/bot). "
                    "Click Best (not 1080p) or Help → Install ffmpeg, then retry."
                )
            self.error_occurred.emit(self.download_id, msg[:220])
            self.status_changed.emit(self.download_id, "error")
        finally:
            if _cookie_file:
                try:
                    os.unlink(_cookie_file)
                except Exception:
                    pass

    def _base_ydl_opts(self, fmt: str, ffmpeg: bool, cookie_file: Optional[str]) -> dict:
        ydl_opts: dict = {
            "format":            fmt,
            "outtmpl":           os.path.join(self.save_path, "%(title)s.%(ext)s"),
            "continuedl":        True,
            "quiet":             True,
            "no_warnings":       True,
            "abort_on_error":    False,
            "ignoreerrors":      False,
            "progress_hooks":    [self._progress_hook],
            "postprocessor_hooks": [self._pp_hook],
        }

        # yt-dlp 2026 defaults to deno-only. Node is installed on most Windows
        # machines (including this one) but was never enabled — without a JS
        # runtime YouTube n-challenge / signature solving fails and every
        # format collapses to "Requested format is not available".
        if shutil.which("node"):
            ydl_opts["js_runtimes"] = {"node": {}}
        elif shutil.which("deno"):
            ydl_opts["js_runtimes"] = {"deno": {}}

        # Android progressive (itag 18) is the most reliable path in 2026
        # SABR/bot environments. Important: the android client often breaks
        # when a cookiefile is attached, so cookiefile is only added for
        # web-oriented attempts (see run() retry without cookies).
        clients = ["android", "tv_downgraded", "web", "web_safari"]
        ydl_opts["extractor_args"] = {"youtube": {"player_client": clients}}

        loc = ffmpeg_location()
        if loc:
            ydl_opts["ffmpeg_location"] = loc
        if self.extra_headers.get("Referer"):
            ydl_opts.setdefault("http_headers", {})["Referer"] = self.extra_headers["Referer"]
        if cookie_file:
            ydl_opts["cookiefile"] = cookie_file
        if self.extract_audio and ffmpeg:
            ydl_opts["postprocessors"] = [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }]
        if self.speed_limit_kbps > 0:
            ydl_opts["ratelimit"] = self.speed_limit_kbps * 1024
        return ydl_opts

    @staticmethod
    def _netscape_domain(hostname: str) -> str:
        """Convert hostname to a Netscape cookie domain that covers subdomains.

        Writing only `www.youtube.com` with include_subdomains=FALSE makes yt-dlp
        miss most auth cookies (which are scoped to `.youtube.com`). That is why
        downloads still hit YouTube's 'Sign in to confirm you're not a bot' even
        when the Chrome extension correctly sent a Cookie header.
        """
        host = (hostname or "").lower().lstrip(".")
        if not host:
            return ""
        parts = host.split(".")
        if len(parts) >= 2:
            return "." + ".".join(parts[-2:])
        return host

    def _write_cookie_file(self) -> Optional[str]:
        cookie_str = self.extra_headers.get("Cookie", "")
        if not cookie_str:
            return None
        import tempfile
        from urllib.parse import urlparse
        try:
            tf = tempfile.NamedTemporaryFile(
                mode="w", suffix=".txt", delete=False, encoding="utf-8"
            )
            tf.write("# Netscape HTTP Cookie File\n")
            try:
                hostname = urlparse(self.url).hostname or ""
            except Exception:
                hostname = ""
            domain = self._netscape_domain(hostname)
            # include_subdomains=TRUE because domain starts with '.'
            for pair in cookie_str.split(";"):
                pair = pair.strip()
                if "=" not in pair:
                    continue
                name, _, val = pair.partition("=")
                name, val = name.strip(), val.strip()
                if not name:
                    continue
                tf.write(f"{domain}\tTRUE\t/\tFALSE\t0\t{name}\t{val}\n")
            tf.close()
            return tf.name
        except Exception:
            return None

    # ── Hooks ──────────────────────────────────────────────────────────

    def _progress_hook(self, d: dict) -> None:
        if self._stop_event.is_set():
            try:
                raise yt_dlp.utils.DownloadCancelled("stopped")
            except AttributeError:
                raise Exception("Download cancelled")
        self._pause_event.wait()

        if d.get("status") == "downloading":
            downloaded = d.get("downloaded_bytes", 0) or 0
            total      = d.get("total_bytes") or d.get("total_bytes_estimate", 0) or 0
            speed      = float(d.get("speed") or 0)
            eta        = int(d.get("eta") or 0)
            pct        = min(int(downloaded * 100 / total), 99) if total > 0 else 0
            fn = d.get("filename", "")
            if fn:
                self.filename_resolved.emit(self.download_id, os.path.basename(fn))
            self.progress_updated.emit(self.download_id, downloaded, speed, eta, pct)

    def _pp_hook(self, d: dict) -> None:
        if d.get("status") == "finished":
            fp = d.get("info_dict", {}).get("filepath", "")
            if fp:
                self.filename_resolved.emit(self.download_id, os.path.basename(fp))
            self.progress_updated.emit(self.download_id, 0, 0.0, 0, 100)
