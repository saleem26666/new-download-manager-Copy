"""
FormatSelectorDialog – dynamic video quality / format picker.

Shows all formats returned by yt-dlp for a given URL, grouped by type:
  • Video + Audio (pre-merged, no ffmpeg needed)
  • Video Only   (needs ffmpeg to merge audio)
  • Audio Only

Also offers:  Download as MP3 (via ffmpeg postprocessor, or best audio as .m4a).

Returns via .get_result():
  {
    "format_id": "137+140" | "best[ext=mp4]/best" | ...,
    "quality":   "1080p" | "720p" | "audio" | ...,
    "extract_audio": False,
    "label":     "1080p MP4 (Video+Audio)",
  }
"""

from typing import Optional

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QPushButton, QDialogButtonBox, QProgressBar,
    QFrame, QAbstractItemView, QWidget, QSizePolicy,
    QTabWidget,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize
from PyQt6.QtGui import QFont, QColor

from core.youtube_downloader import fetch_media_info, has_ffmpeg, YT_DLP_AVAILABLE
from ui.download_table import fmt_size


# ── Background fetch thread ────────────────────────────────────────────

class FetchFormatsThread(QThread):
    ready = pyqtSignal(list, dict)   # formats_list, info_dict
    error = pyqtSignal(str)

    def __init__(self, url: str, parent=None):
        super().__init__(parent)
        self.url = url

    def run(self) -> None:
        try:
            info = fetch_media_info(self.url)
            self.ready.emit(info.get("formats", []), info)
        except Exception as exc:
            self.error.emit(str(exc))


# ── Helpers ────────────────────────────────────────────────────────────

def _fmt_size_safe(n) -> str:
    if not n:
        return "~"
    return fmt_size(int(n))

def _codec_short(codec: str) -> str:
    if not codec or codec == "none":
        return "—"
    return codec.split(".")[0]


# ── Dialog ─────────────────────────────────────────────────────────────

class FormatSelectorDialog(QDialog):
    def __init__(self, url: str, title: str = "", parent=None):
        super().__init__(parent)
        self.url   = url
        self.title = title
        self.setWindowTitle("Select Download Quality")
        self.setMinimumSize(720, 500)
        self.setModal(True)

        self._ffmpeg = has_ffmpeg()
        self._result = {
            "format_id":     "",
            "quality":       "best",
            "extract_audio": False,
            "label":         "Best Quality (Auto)",
        }
        self._fetch_thread: Optional[FetchFormatsThread] = None

        self._build_ui()
        if YT_DLP_AVAILABLE:
            self._fetch_formats()
        else:
            self._show_error("yt-dlp is not installed. Run: pip install yt-dlp")

    # ── Build ──────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        # Header
        hdr = QLabel("Select Download Format")
        hdr.setObjectName("dialogTitle")
        root.addWidget(hdr)

        if self.title:
            title_lbl = QLabel(self.title)
            title_lbl.setStyleSheet("color: #6b7280; font-size: 12px;")
            title_lbl.setWordWrap(True)
            root.addWidget(title_lbl)

        div = QFrame(); div.setFrameShape(QFrame.Shape.HLine); div.setObjectName("divider")
        root.addWidget(div)

        if not self._ffmpeg:
            warn = QLabel(
                "⚠  ffmpeg not found — only pre-merged Video+Audio formats work (up to ~720p).\n"
                "   Video Only tab is disabled. Install ffmpeg for 1080p/4K / MP3:\n"
                "   Help → Install ffmpeg   or   winget install Gyan.FFmpeg"
            )
            warn.setStyleSheet(
                "color: #ff9800; background: #ff980018; border: 1px solid #ff980050;"
                "border-radius: 6px; padding: 6px 10px; font-size: 12px;"
            )
            warn.setWordWrap(True)
            root.addWidget(warn)

        # Loading bar
        self.loading_bar = QProgressBar()
        self.loading_bar.setRange(0, 0)
        self.loading_bar.setFixedHeight(4)
        self.loading_bar.setTextVisible(False)
        root.addWidget(self.loading_bar)

        self.status_lbl = QLabel("Fetching available formats…")
        self.status_lbl.setStyleSheet("color: #6b7280; font-size: 12px;")
        root.addWidget(self.status_lbl)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.setVisible(False)
        root.addWidget(self.tabs)

        # Tab 1: Video + Audio
        self.tbl_combined = self._make_table(
            ["Quality", "Extension", "Size", "FPS", "Video Codec", "Audio Codec"]
        )
        self.tabs.addTab(self.tbl_combined, "🎬  Video + Audio")

        # Tab 2: Video Only (needs ffmpeg)
        self.tbl_video = self._make_table(
            ["Quality", "Extension", "Size", "FPS", "Video Codec"]
        )
        self.tabs.addTab(self.tbl_video, "📹  Video Only (needs ffmpeg)")

        # Tab 3: Audio Only
        self.tbl_audio = self._make_table(
            ["Format", "Extension", "Size", "Bitrate", "Codec"]
        )
        self.tabs.addTab(self.tbl_audio, "🎵  Audio Only")

        # MP3 button
        self.mp3_btn = QPushButton("⬇  Download as MP3  (Audio Extract)")
        self.mp3_btn.setVisible(False)
        self.mp3_btn.clicked.connect(self._select_mp3)
        root.addWidget(self.mp3_btn)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.ok_btn = QPushButton("  Download  ")
        self.ok_btn.setObjectName("primaryBtn")
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.ok_btn)
        root.addLayout(btn_row)

    @staticmethod
    def _make_table(headers: list) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setShowGrid(False)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        t.horizontalHeader().setStretchLastSection(True)
        t.setColumnWidth(0, 90)
        t.setColumnWidth(1, 70)
        return t

    # ── Fetch ──────────────────────────────────────────────────────────

    def _fetch_formats(self) -> None:
        self._fetch_thread = FetchFormatsThread(self.url, self)
        self._fetch_thread.ready.connect(self._on_formats_ready)
        self._fetch_thread.error.connect(self._show_error)
        self._fetch_thread.start()

    def _on_formats_ready(self, formats: list, info: dict) -> None:
        self.loading_bar.setVisible(False)
        self.status_lbl.setVisible(False)
        self.tabs.setVisible(True)
        self.ok_btn.setEnabled(True)
        self.mp3_btn.setVisible(True)

        combined, video_only, audio_only = [], [], []
        seen_combined = set()
        seen_video    = set()

        for f in reversed(formats):   # yt-dlp lists worst→best; we want best first
            vcodec = f.get("vcodec", "none") or "none"
            acodec = f.get("acodec", "none") or "none"
            height = f.get("height") or 0
            ext    = f.get("ext", "")
            fid    = f.get("format_id", "")
            size   = f.get("filesize") or f.get("filesize_approx") or 0
            fps    = f.get("fps") or ""
            note   = f.get("format_note", "") or (f"{height}p" if height else "")
            abr    = f.get("abr") or f.get("tbr") or 0

            has_video = vcodec != "none"
            has_audio = acodec != "none"

            if has_video and has_audio:
                key = (height, ext)
                if key not in seen_combined:
                    seen_combined.add(key)
                    combined.append({
                        "fid": fid, "note": note or f"{height}p", "ext": ext,
                        "size": size, "fps": fps,
                        "vcodec": _codec_short(vcodec),
                        "acodec": _codec_short(acodec),
                        "height": height,
                    })
            elif has_video and not has_audio:
                key = (height, ext)
                if key not in seen_video:
                    seen_video.add(key)
                    video_only.append({
                        "fid": fid, "note": note or f"{height}p", "ext": ext,
                        "size": size, "fps": fps,
                        "vcodec": _codec_short(vcodec),
                        "height": height,
                    })
            elif has_audio and not has_video:
                audio_only.append({
                    "fid": fid,
                    "note": f"{int(abr)}kbps" if abr else note or "audio",
                    "ext": ext, "size": size,
                    "abr": f"{int(abr)} kbps" if abr else "—",
                    "acodec": _codec_short(acodec),
                })

        # Sort by height desc
        combined.sort(key=lambda x: x["height"], reverse=True)
        video_only.sort(key=lambda x: x["height"], reverse=True)

        self._fill_combined(combined)
        self._fill_video(video_only)
        self._fill_audio(audio_only)

        # Connect selection to result
        self.tbl_combined.cellClicked.connect(
            lambda r, _: self._select_combined(r, combined))
        self.tbl_video.cellClicked.connect(
            lambda r, _: self._select_video(r, video_only))
        self.tbl_audio.cellClicked.connect(
            lambda r, _: self._select_audio(r, audio_only))

        # Default: select first combined row
        if combined:
            self.tbl_combined.selectRow(0)
            self._select_combined(0, combined)

    def _fill_combined(self, items: list) -> None:
        t = self.tbl_combined
        t.setRowCount(len(items))
        for r, f in enumerate(items):
            t.setRowHeight(r, 30)
            t.setItem(r, 0, self._cell(f["note"], bold=True))
            t.setItem(r, 1, self._cell(f["ext"].upper()))
            t.setItem(r, 2, self._cell(_fmt_size_safe(f["size"])))
            t.setItem(r, 3, self._cell(str(f["fps"]) if f["fps"] else "—"))
            t.setItem(r, 4, self._cell(f["vcodec"]))
            t.setItem(r, 5, self._cell(f["acodec"]))

    def _fill_video(self, items: list) -> None:
        t = self.tbl_video
        t.setRowCount(len(items))
        for r, f in enumerate(items):
            t.setRowHeight(r, 30)
            t.setItem(r, 0, self._cell(f["note"], bold=True))
            t.setItem(r, 1, self._cell(f["ext"].upper()))
            t.setItem(r, 2, self._cell(_fmt_size_safe(f["size"])))
            t.setItem(r, 3, self._cell(str(f["fps"]) if f["fps"] else "—"))
            t.setItem(r, 4, self._cell(f["vcodec"]))
        if not self._ffmpeg:
            self.tabs.setTabText(1, "📹  Video Only  ⚠ ffmpeg needed")
            self.tabs.setTabEnabled(1, False)

    def _fill_audio(self, items: list) -> None:
        t = self.tbl_audio
        t.setRowCount(len(items))
        for r, f in enumerate(items):
            t.setRowHeight(r, 30)
            t.setItem(r, 0, self._cell(f["note"], bold=True))
            t.setItem(r, 1, self._cell(f["ext"].upper()))
            t.setItem(r, 2, self._cell(_fmt_size_safe(f["size"])))
            t.setItem(r, 3, self._cell(f["abr"]))
            t.setItem(r, 4, self._cell(f["acodec"]))

    @staticmethod
    def _cell(text: str, bold: bool = False) -> QTableWidgetItem:
        item = QTableWidgetItem(str(text))
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if bold:
            font = QFont(); font.setBold(True)
            item.setFont(font)
        return item

    # ── Selection handlers ─────────────────────────────────────────────

    def _select_combined(self, row: int, items: list) -> None:
        if row < len(items):
            f = items[row]
            self._result = {
                "format_id":     f["fid"],
                "quality":       f["note"],
                "extract_audio": False,
                "label":         f"{f['note']} {f['ext'].upper()} (Video+Audio)",
            }

    def _select_video(self, row: int, items: list) -> None:
        if row < len(items):
            f = items[row]
            # Merge (video+audio) requires ffmpeg — without it this used to
            # hard-fail with "merging of multiple formats but ffmpeg is not installed".
            if not self._ffmpeg:
                from PyQt6.QtWidgets import QMessageBox
                QMessageBox.warning(
                    self,
                    "ffmpeg required",
                    "Video-only formats need ffmpeg to merge with audio.\n\n"
                    "Use the 'Video + Audio' tab (pre-merged), or install ffmpeg:\n"
                    "  winget install Gyan.FFmpeg\n"
                    "or use Help → Install ffmpeg in the main app.",
                )
                return
            self._result = {
                "format_id":     f"{f['fid']}+bestaudio",
                "quality":       f["note"],
                "extract_audio": False,
                "label":         f"{f['note']} {f['ext'].upper()} (needs ffmpeg)",
            }

    def _select_audio(self, row: int, items: list) -> None:
        if row < len(items):
            f = items[row]
            self._result = {
                "format_id":     f["fid"],
                "quality":       "audio",
                "extract_audio": False,
                "label":         f"Audio {f['note']} {f['ext'].upper()}",
            }

    def _select_mp3(self) -> None:
        self._result = {
            "format_id":     "bestaudio/best",
            "quality":       "audio",
            "extract_audio": self._ffmpeg,   # use ffmpeg extraction if available
            "label":         "MP3 Audio Extract" if self._ffmpeg else "Best Audio (.m4a)",
        }
        self.accept()

    def _show_error(self, msg: str) -> None:
        self.loading_bar.setVisible(False)
        self.status_lbl.setStyleSheet("color: #f44336; font-size: 12px;")
        self.status_lbl.setText(f"⚠ {msg[:120]}")
        # Still allow download with auto quality
        self.ok_btn.setEnabled(True)
        self.mp3_btn.setVisible(True)

    # ── Result ─────────────────────────────────────────────────────────

    def get_result(self) -> dict:
        return self._result
