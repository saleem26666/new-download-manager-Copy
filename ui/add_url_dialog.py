"""
AddUrlDialog – add a new download.

• Auto-detects if URL is a YouTube link and switches to YouTube mode.
• YouTube mode: quality selector (Best/1080p/720p/480p/360p/Audio Only).
• Regular mode: segments selector + async HEAD probe for file size.
• Clipboard auto-paste on open.
"""

import os
import re
import threading

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QFileDialog,
    QComboBox, QFrame, QProgressBar, QDialogButtonBox,
    QStackedWidget, QWidget, QGroupBox,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QGuiApplication, QFont

from core.downloader import get_file_info
from core.youtube_downloader import is_media_url as is_youtube_url, fetch_media_info as fetch_youtube_info, YT_DLP_AVAILABLE
from ui.download_table import fmt_size


# ── Background threads ─────────────────────────────────────────────────

class FetchInfoThread(QThread):
    info_ready = pyqtSignal(int, bool, str, str)  # size, ranges, url, content_disposition
    info_error = pyqtSignal(str)

    def __init__(self, url, parent=None):
        super().__init__(parent)
        self.url = url

    def run(self):
        try:
            total, ranges, resolved, cd = get_file_info(self.url)
            self.info_ready.emit(total, ranges, resolved or self.url, cd or "")
        except Exception as exc:
            self.info_error.emit(str(exc))


class FetchYouTubeInfoThread(QThread):
    info_ready = pyqtSignal(dict)
    info_error = pyqtSignal(str)

    def __init__(self, url, parent=None):
        super().__init__(parent)
        self.url = url

    def run(self):
        try:
            info = fetch_youtube_info(self.url)
            self.info_ready.emit(info)
        except Exception as exc:
            self.info_error.emit(str(exc))


# ── Helpers ────────────────────────────────────────────────────────────

def _filename_from_url(url: str) -> str:
    path = url.split("?")[0].rstrip("/")
    name = path.rsplit("/", 1)[-1]
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    return name or "download"


def _fmt_duration(secs: int) -> str:
    if not secs:
        return ""
    h, r = divmod(secs, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ── Dialog ─────────────────────────────────────────────────────────────

class AddUrlDialog(QDialog):
    def __init__(self, default_save_path: str, default_segments: int = 8, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add New Download")
        self.setMinimumWidth(560)
        self.setModal(True)

        self._default_save_path = default_save_path
        self._default_segments  = default_segments
        self._fetch_thread      = None
        self._yt_thread         = None
        self._resolved_url      = ""
        self._total_size        = 0
        self._is_youtube        = False
        self._yt_title          = ""

        self._build_ui()
        self._auto_paste_clipboard()

    # ── Build ──────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(14)
        root.setContentsMargins(20, 20, 20, 20)

        # Title
        title = QLabel("Add New Download")
        title.setObjectName("dialogTitle")
        root.addWidget(title)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setObjectName("divider")
        root.addWidget(divider)

        # URL row
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        url_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://  or  https://youtube.com/watch?v=...")
        self.url_edit.textChanged.connect(self._on_url_changed)
        url_row.addWidget(self.url_edit)
        paste_btn = QPushButton("Paste")
        paste_btn.setFixedWidth(60)
        paste_btn.clicked.connect(self._paste_clipboard)
        url_row.addWidget(paste_btn)
        form.addRow("URL:", url_row)
        root.addLayout(form)

        # ── Stacked panels: YouTube vs Regular ─────────────────────────
        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        # Page 0: Regular download
        self._page_regular = self._build_regular_page()
        self.stack.addWidget(self._page_regular)

        # Page 1: YouTube download
        self._page_youtube = self._build_youtube_page()
        self.stack.addWidget(self._page_youtube)

        # Common: save path
        path_form = QFormLayout()
        path_form.setSpacing(10)
        path_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        path_row = QHBoxLayout()
        self.path_edit = QLineEdit(self._default_save_path)
        path_row.addWidget(self.path_edit)
        browse_btn = QPushButton("Browse…")
        browse_btn.setFixedWidth(80)
        browse_btn.clicked.connect(self._browse_path)
        path_row.addWidget(browse_btn)
        path_form.addRow("Save to:", path_row)
        root.addLayout(path_form)

        # Fetch progress bar
        self.fetch_bar = QProgressBar()
        self.fetch_bar.setRange(0, 0)
        self.fetch_bar.setVisible(False)
        self.fetch_bar.setFixedHeight(4)
        root.addWidget(self.fetch_bar)

        # Buttons
        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.button(QDialogButtonBox.StandardButton.Ok).setText("  Download  ")
        btn_box.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primaryBtn")
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        root.addWidget(btn_box)

    def _build_regular_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.size_label = QLabel("—")
        self.size_label.setObjectName("infoLabel")
        form.addRow("File size:", self.size_label)

        self.filename_edit = QLineEdit()
        self.filename_edit.setPlaceholderText("download.zip")
        form.addRow("Filename:", self.filename_edit)

        self.seg_combo = QComboBox()
        for n in range(1, 17):
            self.seg_combo.addItem(f"{n} parts", n)
        idx = self.seg_combo.findData(int(self._default_segments or 8))
        self.seg_combo.setCurrentIndex(idx if idx >= 0 else self.seg_combo.findData(8))
        form.addRow("Segments (1–16):", self.seg_combo)
        return page

    def _build_youtube_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        # YouTube badge
        yt_badge = QLabel("🎬  YouTube / Video Download")
        yt_badge.setStyleSheet(
            "color: #ff4444; font-weight: 700; font-size: 13px; padding: 4px 0;"
        )
        form.addRow("", yt_badge)

        self.yt_title_label = QLabel("Fetching video info…")
        self.yt_title_label.setWordWrap(True)
        self.yt_title_label.setObjectName("infoLabel")
        form.addRow("Title:", self.yt_title_label)

        self.yt_info_label = QLabel("—")
        form.addRow("Info:", self.yt_info_label)

        self.quality_combo = QComboBox()
        qualities = [
            ("Best Quality (Auto)", "best"),
            ("1080p Full HD",       "1080p"),
            ("720p HD",             "720p"),
            ("480p SD",             "480p"),
            ("360p Low",            "360p"),
            ("Audio Only (m4a)",    "audio"),
        ]
        for label, val in qualities:
            self.quality_combo.addItem(label, val)
        form.addRow("Quality:", self.quality_combo)

        if not YT_DLP_AVAILABLE:
            warn = QLabel("⚠  yt-dlp not found. Run:  pip install yt-dlp")
            warn.setStyleSheet("color: #ff9800; font-size: 12px;")
            form.addRow("", warn)

        return page

    # ── Clipboard ──────────────────────────────────────────────────────

    def _auto_paste_clipboard(self) -> None:
        clip = QGuiApplication.clipboard().text().strip()
        if clip.startswith(("http://", "https://", "ftp://")):
            self.url_edit.setText(clip)

    def _paste_clipboard(self) -> None:
        self.url_edit.setText(QGuiApplication.clipboard().text().strip())

    # ── URL change ────────────────────────────────────────────────────

    def _on_url_changed(self, url: str) -> None:
        url = url.strip()
        if not url.startswith(("http://", "https://", "ftp://")):
            return

        if is_youtube_url(url):
            self._switch_to_youtube(url)
        else:
            self._switch_to_regular(url)

    def _switch_to_youtube(self, url: str) -> None:
        self._is_youtube = True
        self.stack.setCurrentIndex(1)
        self._resolved_url = url

        # Debounce
        if hasattr(self, "_debounce"):
            self._debounce.stop()
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(lambda: self._fetch_yt_info(url))
        self._debounce.start(700)

    def _switch_to_regular(self, url: str) -> None:
        self._is_youtube = False
        self.stack.setCurrentIndex(0)
        if not self.filename_edit.text():
            self.filename_edit.setText(_filename_from_url(url))

        if hasattr(self, "_debounce"):
            self._debounce.stop()
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(lambda: self._fetch_regular_info(url))
        self._debounce.start(700)

    # ── Regular fetch ──────────────────────────────────────────────────

    def _fetch_regular_info(self, url: str) -> None:
        if self._fetch_thread and self._fetch_thread.isRunning():
            self._fetch_thread.terminate()
        self.fetch_bar.setVisible(True)
        self.size_label.setText("Checking…")
        self._fetch_thread = FetchInfoThread(url, self)
        self._fetch_thread.info_ready.connect(self._on_regular_info)
        self._fetch_thread.info_error.connect(self._on_regular_error)
        self._fetch_thread.start()

    def _on_regular_info(self, size: int, ranges: bool, resolved: str, cd: str = "") -> None:
        self.fetch_bar.setVisible(False)
        self._total_size   = size
        self._resolved_url = resolved or self.url_edit.text().strip()
        sz  = fmt_size(size) if size > 0 else "Unknown"
        rng = "  ✓ Multi-segment OK" if ranges else "  ✗ Single-segment only"
        self.size_label.setText(f"{sz}{rng}")
        # Prefer Content-Disposition name when the field is empty/generic
        cd_name = ""
        if cd:
            import re as _re
            import urllib.parse as _up
            m = _re.search(r'filename\*?=["\']?(?:UTF-8\'\')?([^"\';\r\n]+)', cd, _re.I)
            if m:
                cd_name = os.path.basename(_up.unquote(m.group(1).strip().strip("\"'")))
        current = self.filename_edit.text().strip()
        if cd_name and (not current or current.lower() in ("download", "file")):
            self.filename_edit.setText(cd_name)
        elif not current:
            self.filename_edit.setText(_filename_from_url(self._resolved_url))

    def _on_regular_error(self, msg: str) -> None:
        self.fetch_bar.setVisible(False)
        self.size_label.setText(f"⚠ {msg[:90]}")

    # ── YouTube fetch ──────────────────────────────────────────────────

    def _fetch_yt_info(self, url: str) -> None:
        if self._yt_thread and self._yt_thread.isRunning():
            self._yt_thread.terminate()
        self.fetch_bar.setVisible(True)
        self.yt_title_label.setText("Fetching video info…")
        self._yt_thread = FetchYouTubeInfoThread(url, self)
        self._yt_thread.info_ready.connect(self._on_yt_info)
        self._yt_thread.info_error.connect(self._on_yt_error)
        self._yt_thread.start()

    def _on_yt_info(self, info: dict) -> None:
        self.fetch_bar.setVisible(False)
        self._yt_title = info.get("title", "")
        self.yt_title_label.setText(self._yt_title or "—")
        dur  = _fmt_duration(info.get("duration", 0))
        size = fmt_size(info.get("filesize", 0)) if info.get("filesize") else "Unknown"
        uploader = info.get("uploader", "")
        parts = [p for p in [uploader, dur, size] if p]
        self.yt_info_label.setText("  •  ".join(parts) if parts else "—")

    def _on_yt_error(self, msg: str) -> None:
        self.fetch_bar.setVisible(False)
        self.yt_title_label.setText(f"⚠ {msg[:100]}")

    # ── Browse ────────────────────────────────────────────────────────

    def _browse_path(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Select Save Folder", self.path_edit.text()
        )
        if path:
            self.path_edit.setText(path)

    # ── Result ────────────────────────────────────────────────────────

    def get_result(self) -> dict:
        url = self._resolved_url or self.url_edit.text().strip()
        if self._is_youtube:
            return {
                "url":        url,
                "filename":   self._yt_title or "youtube_video",
                "save_path":  self.path_edit.text().strip(),
                "segments":   1,
                "quality":    self.quality_combo.currentData(),
                "total_size": self._total_size,
                "is_youtube": True,
            }
        return {
            "url":        url,
            "filename":   self.filename_edit.text().strip() or _filename_from_url(url),
            "save_path":  self.path_edit.text().strip(),
            "segments":   self.seg_combo.currentData(),
            "quality":    "best",
            "total_size": self._total_size,
            "is_youtube": False,
        }
