import sqlite3
import os
import threading
from datetime import datetime
from typing import Optional, List, Dict, Any

APP_DIR = os.path.join(os.path.expanduser("~"), ".idm_clone")
DB_PATH = os.path.join(APP_DIR, "downloads.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url         TEXT    NOT NULL,
    filename    TEXT    NOT NULL,
    save_path   TEXT    NOT NULL,
    total_size  INTEGER DEFAULT 0,
    downloaded  INTEGER DEFAULT 0,
    status      TEXT    DEFAULT 'queued',
    segments    INTEGER DEFAULT 8,
    category    TEXT    DEFAULT 'General',
    speed       REAL    DEFAULT 0.0,
    eta         INTEGER DEFAULT 0,
    error_msg   TEXT    DEFAULT '',
    meta        TEXT    DEFAULT '',
    created_at  TEXT    NOT NULL,
    completed_at TEXT   DEFAULT ''
);

CREATE TABLE IF NOT EXISTS settings (
    key     TEXT PRIMARY KEY,
    value   TEXT NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "save_path":        os.path.join(os.path.expanduser("~"), "Downloads"),
    "segments":         "8",
    "max_concurrent":   "3",
    "theme":            "dark",
    "speed_limit":      "0",
    "ask_now_later":    "1",
    "auto_categorize":  "1",
}

CATEGORY_MAP = {
    "Video":      {"mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v", "ts", "vob", "3gp"},
    "Music":      {"mp3", "flac", "wav", "aac", "ogg", "wma", "m4a", "opus", "alac"},
    "Documents":  {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "epub", "odt", "csv"},
    "Compressed": {"zip", "rar", "7z", "tar", "gz", "bz2", "xz", "iso", "cab", "lz4"},
    "Programs":   {"exe", "msi", "dmg", "apk", "deb", "rpm", "appimage", "pkg"},
    "Images":     {"jpg", "jpeg", "png", "gif", "bmp", "svg", "webp", "tiff", "ico"},
}


def detect_category(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    for category, exts in CATEGORY_MAP.items():
        if ext in exts:
            return category
    return "General"


class Database:
    """Thread-safe SQLite wrapper for download persistence."""

    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._local = threading.local()
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_db()

    # ------------------------------------------------------------------
    # Connection management (one connection per thread)
    # ------------------------------------------------------------------

    def _conn(self) -> sqlite3.Connection:
        if not getattr(self._local, "conn", None):
            self._local.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self._local.conn.row_factory = sqlite3.Row
            self._local.conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn.execute("PRAGMA foreign_keys=ON")
        return self._local.conn

    def _init_db(self) -> None:
        conn = sqlite3.connect(self.db_path)
        conn.executescript(SCHEMA)
        # Migration: older DBs (pre-"meta" column) reused error_msg as a
        # metadata store (quality/format/cookies/referer). That got wiped
        # every time a download errored, silently dropping saved cookies —
        # which is why "resume after error" used to fail for auth-gated
        # hosters like Rapidgator. Add the dedicated column if missing.
        cols = {row[1] for row in conn.execute("PRAGMA table_info(downloads)")}
        if "meta" not in cols:
            conn.execute("ALTER TABLE downloads ADD COLUMN meta TEXT DEFAULT ''")
        # Seed default settings
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
        conn.commit()
        conn.close()

    # ------------------------------------------------------------------
    # Download CRUD
    # ------------------------------------------------------------------

    def add_download(
        self,
        url: str,
        filename: str,
        save_path: str,
        total_size: int = 0,
        segments: int = 8,
    ) -> int:
        category = detect_category(filename)
        now = datetime.now().isoformat(timespec="seconds")
        cur = self._conn().execute(
            """INSERT INTO downloads
               (url, filename, save_path, total_size, downloaded, status, segments, category, created_at)
               VALUES (?, ?, ?, ?, 0, 'queued', ?, ?, ?)""",
            (url, filename, save_path, total_size, segments, category, now),
        )
        self._conn().commit()
        return cur.lastrowid

    def update_download(self, download_id: int, **kwargs) -> None:
        if not kwargs:
            return
        allowed = {
            "status", "downloaded", "total_size", "speed", "eta",
            "error_msg", "meta", "completed_at", "filename", "save_path",
            "segments", "category",
        }
        fields = {k: v for k, v in kwargs.items() if k in allowed}
        if not fields:
            return
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [download_id]
        self._conn().execute(
            f"UPDATE downloads SET {set_clause} WHERE id = ?", values
        )
        self._conn().commit()

    def get_download(self, download_id: int) -> Optional[Dict[str, Any]]:
        row = self._conn().execute(
            "SELECT * FROM downloads WHERE id = ?", (download_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_all_downloads(self, category: Optional[str] = None, status: Optional[str] = None) -> List[Dict[str, Any]]:
        query = "SELECT * FROM downloads"
        params: list = []
        conditions: list = []
        if category and category not in ("All Downloads", "Downloading", "Completed"):
            conditions.append("category = ?")
            params.append(category)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC"
        rows = self._conn().execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def delete_download(self, download_id: int) -> None:
        self._conn().execute("DELETE FROM downloads WHERE id = ?", (download_id,))
        self._conn().commit()

    def get_downloads_by_status(self, status: str) -> List[Dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT * FROM downloads WHERE status = ? ORDER BY created_at DESC", (status,)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_incomplete_downloads(self) -> List[Dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT * FROM downloads WHERE status NOT IN ('completed', 'error') ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def get_setting(self, key: str, fallback: str = "") -> str:
        row = self._conn().execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row[0] if row else fallback

    def set_setting(self, key: str, value: str) -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value)
        )
        self._conn().commit()

    def get_all_settings(self) -> Dict[str, str]:
        rows = self._conn().execute("SELECT key, value FROM settings").fetchall()
        return {r[0]: r[1] for r in rows}

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def get_stats(self) -> Dict[str, int]:
        conn = self._conn()
        total = conn.execute("SELECT COUNT(*) FROM downloads").fetchone()[0]
        downloading = conn.execute(
            "SELECT COUNT(*) FROM downloads WHERE status = 'downloading'"
        ).fetchone()[0]
        completed = conn.execute(
            "SELECT COUNT(*) FROM downloads WHERE status = 'completed'"
        ).fetchone()[0]
        queued = conn.execute(
            "SELECT COUNT(*) FROM downloads WHERE status = 'queued'"
        ).fetchone()[0]
        paused = conn.execute(
            "SELECT COUNT(*) FROM downloads WHERE status = 'paused'"
        ).fetchone()[0]
        return {
            "total": total,
            "downloading": downloading,
            "completed": completed,
            "queued": queued,
            "paused": paused,
        }
