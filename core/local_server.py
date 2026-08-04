"""
LocalServer – lightweight HTTP bridge between the Chrome extension and the app.

Uses a thread-safe queue.Queue + QTimer instead of Qt signals across threads,
which is more reliable on all platforms.

Endpoints
---------
GET  /ping          → {"status":"ok","version":"1.0.0"}
POST /download      → body: {url, quality?, format_id?, filename?}
                    → {"success":true}
GET  /downloads     → list of recent downloads from DB
OPTIONS  *          → CORS preflight (needed for extension fetch())
"""

import json
import queue
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional

from PyQt6.QtCore import QThread, QTimer, pyqtSignal

PORT = 6677

# Thread-safe queue: server thread puts items, main thread QTimer drains them
_download_queue: queue.Queue = queue.Queue()


# ── Request handler ────────────────────────────────────────────────────

class _Handler(BaseHTTPRequestHandler):
    db = None   # injected before server starts

    def do_OPTIONS(self) -> None:
        self.send_response(200)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/ping":
            self._json(200, {"status": "ok", "version": "1.0.0", "port": PORT})

        elif self.path.startswith("/downloads"):
            rows = []
            if self.db:
                try:
                    rows = [
                        {
                            "id":       r["id"],
                            "filename": r["filename"],
                            "status":   r["status"],
                            "progress": round(
                                r["downloaded"] * 100 / r["total_size"], 1
                            ) if r["total_size"] > 0 else 0,
                            "speed": r["speed"],
                            "eta":   r["eta"],
                        }
                        for r in self.db.get_all_downloads()[:20]
                    ]
                except Exception:
                    pass
            self._json(200, {"downloads": rows})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path != "/download":
            self._json(404, {"error": "not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", 0))
            body   = self.rfile.read(length)
            data   = json.loads(body or b"{}")
        except Exception:
            self._json(400, {"success": False, "error": "invalid JSON"})
            return

        url       = (data.get("url") or "").strip()
        quality   = data.get("quality", "best")
        format_id = data.get("format_id", "")
        filename  = data.get("filename", "")
        category  = data.get("category", "")
        referer   = data.get("referer", "")
        cookies   = data.get("cookies", "")   # Cookie header string

        if not url:
            self._json(400, {"success": False, "error": "url is required"})
            return

        # Put into thread-safe queue — main thread QTimer will pick it up
        _download_queue.put((url, quality, format_id, filename, category, referer, cookies))
        self._json(200, {"success": True})

    # ── Helpers ────────────────────────────────────────────────────────
    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin",  "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code: int, data: dict) -> None:
        body = json.dumps(data).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type",   "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass   # suppress console noise


# ── QThread wrapper ────────────────────────────────────────────────────

class LocalServer(QThread):
    """Runs the HTTP server in a background QThread.

    Download requests are delivered to the main thread via a QTimer
    that drains a thread-safe queue — no cross-thread signal needed.
    """

    download_requested = pyqtSignal(str, str, str, str, str, str, str)  # url, quality, format_id, filename, category, referer, cookies
    started_ok         = pyqtSignal(int)                  # port
    failed             = pyqtSignal(str)                  # error message

    def __init__(self, db=None, parent=None):
        super().__init__(parent)
        self._db     = db
        self._server: Optional[HTTPServer] = None

        # QTimer runs on main thread — polls the queue every 200 ms
        self._poll_timer = QTimer()
        self._poll_timer.setInterval(200)
        self._poll_timer.timeout.connect(self._drain_queue)

    def start(self, priority=QThread.Priority.InheritPriority) -> None:  # type: ignore[override]
        self._poll_timer.start()
        super().start(priority)

    def run(self) -> None:
        _Handler.db = self._db

        try:
            self._server = HTTPServer(("127.0.0.1", PORT), _Handler)
            self._server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._server.timeout = 0.5
            self.started_ok.emit(PORT)
            while not self.isInterruptionRequested():
                self._server.handle_request()
        except OSError as exc:
            self.failed.emit(f"Local server error (port {PORT}): {exc}")

    def _drain_queue(self) -> None:
        """Called on the main thread every 200 ms — emits pending downloads."""
        while not _download_queue.empty():
            try:
                item = _download_queue.get_nowait()
                # Support both old 4-tuple and new 7-tuple format
                if len(item) == 4:
                    url, quality, format_id, filename = item
                    category = referer = cookies = ""
                else:
                    url, quality, format_id, filename, category, referer, cookies = item
                self.download_requested.emit(url, quality, format_id, filename, category, referer, cookies)
            except queue.Empty:
                break
            except Exception:
                pass

    def stop(self) -> None:
        self._poll_timer.stop()
        self.requestInterruption()
        if self._server:
            try:
                self._server.server_close()
            except Exception:
                pass
