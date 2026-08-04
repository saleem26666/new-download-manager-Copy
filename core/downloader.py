"""
Multi-segment download engine.

Architecture
------------
DownloadWorker (QThread)
 └── N SegmentThread (threading.Thread)
       • Each downloads a byte range to a .part<N> temp file.
       • Supports pause / resume / stop via threading.Event flags.
       • On resume, temp files are inspected for already-downloaded bytes
         so nothing is re-downloaded.

Signals emitted by DownloadWorker:
  progress_updated(id, downloaded_bytes, speed_bps, eta_seconds, pct)
  status_changed(id, status_str)
  error_occurred(id, error_msg)
  download_complete(id)
"""

import os
import time
import threading
from typing import List, Optional

import requests
from PyQt6.QtCore import QThread, pyqtSignal

CHUNK_SIZE = 1 << 17   # 128 KiB per read
CONNECT_TIMEOUT = 15   # seconds
READ_TIMEOUT = 30      # seconds
MAX_RETRIES = 3


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _tmp_dir(save_path: str, filename: str) -> str:
    return os.path.join(save_path, f".{filename}.idmtmp")


def _part_file(tmp_dir: str, segment_id: int) -> str:
    return os.path.join(tmp_dir, f"part_{segment_id:04d}")


def _is_html_response(headers) -> bool:
    ct = (headers.get("Content-Type") or "").lower()
    return "text/html" in ct or "application/xhtml" in ct


def _is_generic_filename(name: str) -> bool:
    base = os.path.basename(str(name or "")).strip()
    if not base:
        return True
    stem, _ext = os.path.splitext(base)
    low = stem.lower()
    if low in ("download", "file", "unknown", "youtube_video", "watch"):
        return True
    # UUID-ish CDN tokens
    if len(stem) >= 8 and all(c in "0123456789abcdef-" for c in low):
        return True
    return False


def _filename_from_content_disposition(cd: str) -> str:
    if not cd:
        return ""
    import re as _re
    import urllib.parse as _up
    m = _re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)", cd, _re.I)
    if not m:
        m = _re.search(r'filename\s*=\s*"([^"]+)"', cd, _re.I)
    if not m:
        m = _re.search(r"filename\s*=\s*([^;]+)", cd, _re.I)
    if not m:
        return ""
    fn = _up.unquote(m.group(1).strip().strip("\"'"))
    fn = os.path.basename(fn.replace("\\", "/"))
    return fn if fn and not _is_generic_filename(fn) else ""


def _file_looks_like_html(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(512).lstrip().lower()
        return head.startswith(b"<!doctype html") or head.startswith(b"<html")
    except OSError:
        return False


def get_file_info(url: str, timeout: int = CONNECT_TIMEOUT, extra_headers: dict = None):
    """Return (total_size, supports_range, final_url, content_disposition).  Size=0 means unknown.

    Raises RuntimeError with a clear message if the server returns an HTML page
    instead of a file (expired hoster link, captcha, login wall, etc.).
    """
    base_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        **(extra_headers or {}),
    }

    def _check_not_html(resp) -> None:
        if _is_html_response(resp.headers):
            raise RuntimeError(
                "Server returned a web page instead of a file "
                "(link expired, captcha, or Premium required). "
                "Re-open the file page in your browser and click Download again."
            )

    try:
        r = requests.head(url, allow_redirects=True, timeout=timeout, headers=base_headers)
        r.raise_for_status()
        # Some hosters return text/html on HEAD even for real files — only
        # hard-fail when Content-Disposition is also missing (no real file).
        cd = r.headers.get("Content-Disposition", "")
        if _is_html_response(r.headers) and not cd:
            raise RuntimeError("html")
        total = int(r.headers.get("Content-Length", 0) or 0)
        ranges = r.headers.get("Accept-Ranges", "none").lower() != "none"
        return total, ranges, r.url, cd
    except Exception:
        # Fall back to GET with stream
        r = requests.get(url, stream=True, timeout=timeout,
                         headers=base_headers, allow_redirects=True)
        r.raise_for_status()
        _check_not_html(r)
        total = int(r.headers.get("Content-Length", 0) or 0)
        ranges = r.headers.get("Accept-Ranges", "none").lower() != "none"
        cd = r.headers.get("Content-Disposition", "")
        r.close()
        return total, ranges, r.url, cd


# ---------------------------------------------------------------------------
# Segment thread
# ---------------------------------------------------------------------------

class SegmentThread(threading.Thread):
    """Downloads a single byte range to a temp file."""

    def __init__(
        self,
        segment_id: int,
        url: str,
        range_start: int,
        range_end: int,       # inclusive; -1 for "no range / full file"
        part_file: str,
        shared_counter,       # list[int] – index 0 is the shared byte counter
        lock: threading.Lock,
        pause_event: threading.Event,
        stop_event: threading.Event,
        error_bag: dict,
        extra_headers: dict = None,
        header_bag: dict = None,
    ):
        super().__init__(daemon=True)
        self.segment_id = segment_id
        self.url = url
        # NEVER name these self.start / self.end — Thread.start() is the
        # method that launches the worker. Assigning an int to self.start
        # caused Rapidgator/HTTP downloads to crash with:
        #   TypeError: 'int' object is not callable
        self.range_start = range_start
        self.range_end = range_end
        self.part_file = part_file
        self.shared_counter = shared_counter
        self.lock = lock
        self.pause_event = pause_event
        self.stop_event = stop_event
        self.error_bag = error_bag
        self.extra_headers = extra_headers or {}
        self.header_bag = header_bag if header_bag is not None else {}
        self.done = False

    # ------------------------------------------------------------------ run

    def run(self) -> None:
        resume_offset = 0
        if os.path.exists(self.part_file):
            resume_offset = os.path.getsize(self.part_file)

        actual_start = self.range_start + resume_offset
        if self.range_end != -1 and actual_start > self.range_end:
            self.done = True
            return  # already complete

        for attempt in range(MAX_RETRIES):
            if self.stop_event.is_set():
                return
            try:
                self._fetch(actual_start, resume_offset)
                self.done = True
                return
            except Exception as exc:
                if self.stop_event.is_set():
                    return
                if attempt < MAX_RETRIES - 1:
                    time.sleep(2 ** attempt)
                    # recalculate resume offset in case partial data was written
                    if os.path.exists(self.part_file):
                        resume_offset = os.path.getsize(self.part_file)
                    actual_start = self.range_start + resume_offset
                else:
                    self.error_bag[self.segment_id] = str(exc)

    def _fetch(self, actual_start: int, resume_offset: int) -> None:
        headers: dict = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
            **self.extra_headers,
        }
        if self.range_end == -1:
            pass
        else:
            headers["Range"] = f"bytes={actual_start}-{self.range_end}"

        with requests.get(
            self.url,
            headers=headers,
            stream=True,
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            allow_redirects=True,
        ) as resp:
            resp.raise_for_status()
            # Catch expired hoster links that return an HTML error page
            if _is_html_response(resp.headers) and resume_offset == 0:
                raise RuntimeError(
                    "Server returned a web page instead of a file "
                    "(link expired, captcha, or Premium required). "
                    "Re-open the file page in your browser and click Download again."
                )
            # Remember Content-Disposition from the real GET (HEAD often omits it)
            if self.segment_id == 0 and resume_offset == 0:
                cd = resp.headers.get("Content-Disposition", "")
                if cd:
                    with self.lock:
                        self.header_bag["content_disposition"] = cd
            mode = "ab" if resume_offset > 0 else "wb"
            with open(self.part_file, mode) as fh:
                for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                    if self.stop_event.is_set():
                        return
                    self.pause_event.wait()   # blocks here while paused
                    if chunk:
                        fh.write(chunk)
                        with self.lock:
                            self.shared_counter[0] += len(chunk)


# ---------------------------------------------------------------------------
# Main worker (QThread)
# ---------------------------------------------------------------------------

class DownloadWorker(QThread):
    progress_updated = pyqtSignal(int, int, float, int, int)   # id, bytes, speed, eta, pct
    status_changed   = pyqtSignal(int, str)
    error_occurred   = pyqtSignal(int, str)
    download_complete = pyqtSignal(int)
    filename_resolved = pyqtSignal(int, str)

    def __init__(
        self,
        download_id: int,
        url: str,
        save_path: str,
        filename: str,
        total_size: int,
        already_downloaded: int = 0,
        segments: int = 8,
        extra_headers: dict = None,
    ):
        super().__init__()
        self.download_id = download_id
        self.url = url
        self.save_path = save_path
        self.filename = filename
        self.total_size = total_size
        self.already_downloaded = already_downloaded
        self.segments = segments
        self.extra_headers = extra_headers or {}

        # Synchronisation primitives
        self._pause_event = threading.Event()
        self._pause_event.set()          # not paused initially
        self._stop_event  = threading.Event()

        # Shared progress counter (mutated by segment threads)
        self._counter: List[int] = [already_downloaded]
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public control API (safe to call from any thread)
    # ------------------------------------------------------------------

    def pause(self) -> None:
        self._pause_event.clear()
        self.status_changed.emit(self.download_id, "paused")

    def resume(self) -> None:
        self._pause_event.set()
        self.status_changed.emit(self.download_id, "downloading")

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.set()   # unblock if paused

    # ------------------------------------------------------------------
    # QThread entry point
    # ------------------------------------------------------------------

    def run(self) -> None:
        try:
            self._run_download()
        except Exception as exc:
            self.error_occurred.emit(self.download_id, str(exc))
            self.status_changed.emit(self.download_id, "error")

    def _run_download(self) -> None:
        self.status_changed.emit(self.download_id, "downloading")

        # ---- 1. Resolve file info ----------------------------------------
        # Hoster CDN links (Rapidgator etc.) are often short-lived/one-shot;
        # a lone network blip on the first request shouldn't dead-end the
        # download and force the user to notice + click Resume (which used
        # to lose the cookies anyway). Retry once in-process first.
        total = supports_range = resolved_url = content_disp = None
        last_exc: Optional[Exception] = None
        for attempt in range(2):
            if self._stop_event.is_set():
                self.status_changed.emit(self.download_id, "stopped")
                return
            try:
                total, supports_range, resolved_url, content_disp = get_file_info(
                    self.url, extra_headers=self.extra_headers
                )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                if attempt == 0:
                    time.sleep(1.5)
        if last_exc is not None:
            hint = ""
            if "403" in str(last_exc) or "404" in str(last_exc) or "410" in str(last_exc):
                hint = " — link may have expired; re-open the page in your browser and click Download again."
            self.error_occurred.emit(self.download_id, f"Cannot reach URL: {last_exc}{hint}")
            self.status_changed.emit(self.download_id, "error")
            return

        if total > 0:
            self.total_size = total
        if resolved_url:
            self.url = resolved_url

        # Extract real filename from Content-Disposition if current name is generic
        cd_name = _filename_from_content_disposition(content_disp or "")
        if cd_name and _is_generic_filename(self.filename):
            self.filename = cd_name
            self.filename_resolved.emit(self.download_id, self.filename)

        # ---- 2. Determine segment layout ---------------------------------
        num_segs = self.segments if (supports_range and self.total_size > 0) else 1
        tmp_dir  = _tmp_dir(self.save_path, self.filename)
        os.makedirs(tmp_dir, exist_ok=True)

        seg_ranges = self._calc_ranges(num_segs)

        # ---- 3. Initialise shared counter with already-written bytes ------
        already = sum(
            os.path.getsize(_part_file(tmp_dir, i))
            for i in range(num_segs)
            if os.path.exists(_part_file(tmp_dir, i))
        )
        with self._lock:
            self._counter[0] = already

        # ---- 4. Launch segment threads ------------------------------------
        error_bag: dict = {}
        header_bag: dict = {}
        threads: List[SegmentThread] = []

        for i, (range_start, range_end) in enumerate(seg_ranges):
            t = SegmentThread(
                segment_id=i,
                url=self.url,
                range_start=range_start,
                range_end=range_end,
                part_file=_part_file(tmp_dir, i),
                shared_counter=self._counter,
                lock=self._lock,
                pause_event=self._pause_event,
                stop_event=self._stop_event,
                error_bag=error_bag,
                extra_headers=self.extra_headers,
                header_bag=header_bag,
            )
            threads.append(t)
            t.start()

        # ---- 5. Monitor progress while threads run -----------------------
        speed_window: List[float] = []
        last_bytes = self._counter[0]
        last_time  = time.monotonic()
        name_from_get = False

        while any(t.is_alive() for t in threads):
            if self._stop_event.is_set():
                for t in threads:
                    t.join(timeout=2)
                self.status_changed.emit(self.download_id, "stopped")
                return

            # Late name from real GET Content-Disposition (Rapidgator)
            if not name_from_get and _is_generic_filename(self.filename):
                late_cd = header_bag.get("content_disposition", "")
                late_name = _filename_from_content_disposition(late_cd)
                if late_name:
                    self.filename = late_name
                    self.filename_resolved.emit(self.download_id, self.filename)
                    name_from_get = True

            time.sleep(0.5)
            now      = time.monotonic()
            cur_bytes = self._counter[0]
            delta_t   = now - last_time
            delta_b   = cur_bytes - last_bytes

            speed_bps = delta_b / delta_t if delta_t > 0 else 0.0
            speed_window.append(speed_bps)
            if len(speed_window) > 10:
                speed_window.pop(0)
            avg_speed = sum(speed_window) / len(speed_window)

            remaining = max(0, self.total_size - cur_bytes)
            eta = int(remaining / avg_speed) if avg_speed > 0 else 0

            pct = int(cur_bytes * 100 / self.total_size) if self.total_size > 0 else 0
            pct = min(pct, 100)

            self.progress_updated.emit(
                self.download_id, cur_bytes, avg_speed, eta, pct
            )
            last_bytes = cur_bytes
            last_time  = now

        # ---- 6. Check for segment errors ---------------------------------
        if error_bag:
            msg = "; ".join(f"Segment {k}: {v}" for k, v in error_bag.items())
            self.error_occurred.emit(self.download_id, msg)
            self.status_changed.emit(self.download_id, "error")
            return

        if self._stop_event.is_set():
            self.status_changed.emit(self.download_id, "stopped")
            return

        # Final late rename from GET headers (if monitor loop missed it)
        if _is_generic_filename(self.filename):
            late_cd = header_bag.get("content_disposition", "")
            late_name = _filename_from_content_disposition(late_cd)
            if late_name:
                self.filename = late_name
                self.filename_resolved.emit(self.download_id, self.filename)

        # ---- 7. Merge segments into final file ---------------------------
        self.status_changed.emit(self.download_id, "merging")
        try:
            self._merge_segments(tmp_dir, num_segs)
        except Exception as exc:
            self.error_occurred.emit(self.download_id, f"Merge failed: {exc}")
            self.status_changed.emit(self.download_id, "error")
            return

        final_path = os.path.join(self.save_path, self.filename)
        # ---- 8. Reject HTML masquerading as a completed file -------------
        if _file_looks_like_html(final_path):
            try:
                os.remove(final_path)
            except OSError:
                pass
            self.error_occurred.emit(
                self.download_id,
                "Download saved an HTML page instead of a real file "
                "(link expired or Premium required). Re-open the file page and try again.",
            )
            self.status_changed.emit(self.download_id, "error")
            return

        # ---- 9. Final progress ping and completion -----------------------
        final_size = os.path.getsize(final_path)
        self.progress_updated.emit(self.download_id, final_size, 0.0, 0, 100)
        self.status_changed.emit(self.download_id, "completed")
        self.download_complete.emit(self.download_id)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _calc_ranges(self, num_segs: int):
        if num_segs == 1 or self.total_size == 0:
            return [(-1, -1)]   # sentinel: no Range header
        size   = self.total_size
        chunk  = size // num_segs
        ranges = []
        for i in range(num_segs):
            start = i * chunk
            end   = start + chunk - 1 if i < num_segs - 1 else size - 1
            ranges.append((start, end))
        return ranges

    def _merge_segments(self, tmp_dir: str, num_segs: int) -> None:
        dest = os.path.join(self.save_path, self.filename)
        with open(dest, "wb") as out:
            for i in range(num_segs):
                part = _part_file(tmp_dir, i)
                with open(part, "rb") as inp:
                    while True:
                        buf = inp.read(1 << 20)   # 1 MiB read buffer
                        if not buf:
                            break
                        out.write(buf)
                os.remove(part)
        # Remove temp dir if empty
        try:
            os.rmdir(tmp_dir)
        except OSError:
            pass
