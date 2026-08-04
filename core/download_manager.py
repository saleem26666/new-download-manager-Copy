"""
DownloadManager – orchestrates all workers and enforces queue policy.

New in this version
-------------------
• Auto-categorize: on completion, move the file into a category subfolder
  (Videos/, Music/, Documents/, Compressed/, Programs/) if the
  "auto_categorize" setting is enabled.
• format_id / extract_audio forwarded to YouTubeWorker.
• pause_all / resume_all / stop_all bulk ops.
• delete_completed convenience method.
"""

import os
import shutil
from datetime import datetime
from typing import Dict, Union

from PyQt6.QtCore import QObject, pyqtSignal

from core.database import Database, detect_category
from core.downloader import DownloadWorker
from core.youtube_downloader import YouTubeWorker, is_media_url

Worker = Union[DownloadWorker, YouTubeWorker]

# Category → subfolder name
CATEGORY_FOLDERS = {
    "Video":      "Videos",
    "Music":      "Music",
    "Documents":  "Documents",
    "Compressed": "Compressed",
    "Programs":   "Programs",
    "Images":     "Images",
}


class DownloadManager(QObject):
    progress_updated  = pyqtSignal(int, int, float, int, int)
    status_changed    = pyqtSignal(int, str)
    error_occurred    = pyqtSignal(int, str)
    download_complete = pyqtSignal(int)
    download_added    = pyqtSignal(int)
    filename_resolved = pyqtSignal(int, str)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db: Database = db
        self._workers: Dict[int, Worker] = {}

    # ──────────────────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────────────────

    def add_download(
        self,
        url: str,
        filename: str,
        save_path: str,
        segments: int = None,
        quality: str = "best",
        format_id: str = "",
        extract_audio: bool = False,
        extra_headers: dict = None,
        auto_start: bool = True,
    ) -> int:
        os.makedirs(save_path, exist_ok=True)

        if segments is None:
            try:
                segments = int(self.db.get_setting("segments", "8"))
            except Exception:
                segments = 8
        segments = max(1, min(16, int(segments)))

        if not is_media_url(url):
            filename = self._resolve_filename(save_path, filename)

        dl_id = self.db.add_download(
            url=url,
            filename=filename,
            save_path=save_path,
            segments=segments,
        )
        # Store yt-dlp options (quality/format/cookies/referer) in the
        # dedicated "meta" column — kept separate from error_msg so that a
        # failed attempt never wipes out the cookies/referer needed to
        # retry/resume (this used to silently break Resume for hosters
        # like Rapidgator that require auth cookies on every request).
        meta = []
        if quality and quality != "best":
            meta.append(f"quality:{quality}")
        if format_id:
            meta.append(f"fid:{format_id}")
        if extract_audio:
            meta.append("mp3:1")
        if extra_headers:
            import json
            meta.append(f"headers:{json.dumps(extra_headers)}")
        if meta:
            self.db.update_download(dl_id, meta="|".join(meta))

        self.download_added.emit(dl_id)
        if auto_start:
            self._maybe_start(dl_id)
        return dl_id

    def start_download(self, download_id: int) -> None:
        row = self.db.get_download(download_id)
        if not row:
            return
        if download_id in self._workers and self._workers[download_id].isRunning():
            return

        speed_kbps = int(self.db.get_setting("speed_limit", "0"))
        url = row["url"]

        if is_media_url(url):
            # Parse stored metadata
            meta = self._parse_meta(row.get("meta", ""))
            import json as _json2
            extra_hdrs_yt = {}
            if "headers" in meta:
                try: extra_hdrs_yt = _json2.loads(meta["headers"])
                except Exception: pass
            worker = YouTubeWorker(
                download_id=download_id,
                url=url,
                save_path=row["save_path"],
                quality=meta.get("quality", "best"),
                format_id=meta.get("fid", ""),
                speed_limit_kbps=speed_kbps,
                extract_audio=meta.get("mp3") == "1",
                extra_headers=extra_hdrs_yt,
            )
            worker.filename_resolved.connect(self._on_filename_resolved)
        else:
            import json as _json
            meta = self._parse_meta(row.get("meta", ""))
            extra_hdrs = {}
            if "headers" in meta:
                try: extra_hdrs = _json.loads(meta["headers"])
                except Exception: pass
            worker = DownloadWorker(
                download_id=download_id,
                url=url,
                save_path=row["save_path"],
                filename=row["filename"],
                total_size=row["total_size"],
                already_downloaded=row["downloaded"],
                segments=row["segments"],
                extra_headers=extra_hdrs,
            )
            worker.filename_resolved.connect(self._on_filename_resolved)

        self._wire_worker(worker)
        self._workers[download_id] = worker
        worker.start()
        self.db.update_download(download_id, status="downloading")

    def pause_download(self, download_id: int) -> None:
        w = self._workers.get(download_id)
        if w and w.isRunning():
            w.pause()
        self.db.update_download(download_id, status="paused")
        self.status_changed.emit(download_id, "paused")

    def resume_download(self, download_id: int) -> None:
        row = self.db.get_download(download_id)
        if not row:
            return
        w = self._workers.get(download_id)
        if w and w.isRunning():
            w.resume()
            self.db.update_download(download_id, status="downloading")
            self.status_changed.emit(download_id, "downloading")
        else:
            self.start_download(download_id)

    def stop_download(self, download_id: int) -> None:
        w = self._workers.get(download_id)
        if w:
            w.stop()
        self.db.update_download(download_id, status="stopped")
        self.status_changed.emit(download_id, "stopped")

    def delete_download(self, download_id: int, remove_file: bool = False) -> None:
        self.stop_download(download_id)
        row = self.db.get_download(download_id)
        if row and remove_file:
            fp = os.path.join(row["save_path"], row["filename"])
            if os.path.exists(fp):
                try:
                    os.remove(fp)
                except OSError:
                    pass
        self._workers.pop(download_id, None)
        self.db.delete_download(download_id)

    def restart_download(self, download_id: int) -> None:
        self.stop_download(download_id)
        self.db.update_download(download_id, downloaded=0, status="queued")
        self.start_download(download_id)

    # ── Bulk ops ───────────────────────────────────────────────────────

    def pause_all(self) -> None:
        for dl_id in list(self._workers.keys()):
            self.pause_download(dl_id)

    def resume_all(self) -> None:
        for row in self.db.get_downloads_by_status("paused"):
            self.resume_download(row["id"])
        for row in self.db.get_downloads_by_status("stopped"):
            self.resume_download(row["id"])

    def start_queue(self) -> int:
        """Resume paused/stopped and fill concurrent slots from queued items."""
        self.resume_all()
        started = 0
        max_c = int(self.db.get_setting("max_concurrent", "3"))
        while self.get_active_count() < max_c:
            next_id = None
            for row in self.db.get_downloads_by_status("queued"):
                if row["id"] not in self._workers:
                    next_id = row["id"]
                    break
            if next_id is None:
                break
            self.start_download(next_id)
            started += 1
        return started + self.get_active_count()

    def stop_all(self) -> None:
        for dl_id in list(self._workers.keys()):
            self.stop_download(dl_id)

    def delete_completed(self) -> list:
        rows = self.db.get_downloads_by_status("completed")
        ids = [r["id"] for r in rows]
        for dl_id in ids:
            self.db.delete_download(dl_id)
        return ids

    def restore_incomplete(self) -> None:
        for row in self.db.get_incomplete_downloads():
            if row["status"] in ("downloading", "queued"):
                self.db.update_download(row["id"], status="paused")
                self.status_changed.emit(row["id"], "paused")

    def get_active_count(self) -> int:
        return sum(1 for w in self._workers.values() if w.isRunning())

    def apply_speed_limit(self, kbps: int) -> None:
        self.db.set_setting("speed_limit", str(kbps))

    # ──────────────────────────────────────────────────────────────────
    # Private
    # ──────────────────────────────────────────────────────────────────

    def _maybe_start(self, dl_id: int) -> None:
        max_c = int(self.db.get_setting("max_concurrent", "3"))
        if self.get_active_count() < max_c:
            self.start_download(dl_id)
        else:
            self.db.update_download(dl_id, status="queued")
            self.status_changed.emit(dl_id, "queued")

    def _wire_worker(self, w: Worker) -> None:
        w.progress_updated.connect(self._on_progress)
        w.status_changed.connect(self._on_status)
        w.error_occurred.connect(self._on_error)
        w.download_complete.connect(self._on_complete)

    def _on_progress(self, dl_id, downloaded, speed, eta, pct):
        self.db.update_download(dl_id, downloaded=downloaded, speed=speed, eta=eta)
        self.progress_updated.emit(dl_id, downloaded, speed, eta, pct)

    def _on_status(self, dl_id, status):
        self.db.update_download(dl_id, status=status)
        self.status_changed.emit(dl_id, status)

    def _on_error(self, dl_id, msg):
        self.db.update_download(dl_id, status="error", error_msg=msg)
        self.error_occurred.emit(dl_id, msg)
        self._workers.pop(dl_id, None)
        self._start_next_queued()

    def _on_complete(self, dl_id: int) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        self.db.update_download(dl_id, status="completed", completed_at=now, speed=0, eta=0)
        self._auto_categorize(dl_id)
        self.download_complete.emit(dl_id)
        self._workers.pop(dl_id, None)
        self._start_next_queued()

    def _on_filename_resolved(self, dl_id: int, filename: str) -> None:
        cat = detect_category(filename)
        self.db.update_download(dl_id, filename=filename, category=cat)
        self.filename_resolved.emit(dl_id, filename)

    def _start_next_queued(self) -> None:
        max_c = int(self.db.get_setting("max_concurrent", "3"))
        while self.get_active_count() < max_c:
            next_id = None
            for row in self.db.get_downloads_by_status("queued"):
                if row["id"] not in self._workers:
                    next_id = row["id"]
                    break
            if next_id is None:
                break
            self.start_download(next_id)

    def _auto_categorize(self, dl_id: int) -> None:
        """Move completed file into a category subfolder if setting enabled."""
        if self.db.get_setting("auto_categorize", "1") != "1":
            return
        row = self.db.get_download(dl_id)
        if not row:
            return
        category = row.get("category", "General")
        subfolder = CATEGORY_FOLDERS.get(category)
        if not subfolder:
            return
        src = os.path.join(row["save_path"], row["filename"])
        if not os.path.exists(src):
            return
        dest_dir = os.path.join(row["save_path"], subfolder)
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, row["filename"])
        # Avoid overwrite
        if os.path.exists(dest):
            base, ext = os.path.splitext(row["filename"])
            c = 1
            while os.path.exists(dest):
                dest = os.path.join(dest_dir, f"{base} ({c}){ext}")
                c += 1
        try:
            shutil.move(src, dest)
            new_fn = os.path.basename(dest)
            self.db.update_download(dl_id, save_path=dest_dir, filename=new_fn)
        except OSError:
            pass   # silently skip if move fails

    @staticmethod
    def _parse_meta(meta_str: str) -> dict:
        """Parse pipe-separated key:value metadata stored in the meta field."""
        result = {}
        if not meta_str:
            return result
        for part in meta_str.split("|"):
            if ":" in part:
                k, v = part.split(":", 1)
                result[k.strip()] = v.strip()
        return result

    @staticmethod
    def _resolve_filename(save_path: str, filename: str) -> str:
        dest = os.path.join(save_path, filename)
        if not os.path.exists(dest):
            return filename
        name, _, ext = filename.rpartition(".")
        c = 1
        while True:
            new_name = f"{name} ({c}).{ext}" if ext else f"{filename} ({c})"
            if not os.path.exists(os.path.join(save_path, new_name)):
                return new_name
            c += 1
