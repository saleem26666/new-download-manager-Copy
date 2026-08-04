"""
MainWindow – Full IDM-style interface.

Menu bar:
  Tasks | File | Downloads | View | Help

Downloads menu (matches real IDM):
  Resume All | Pause All | Stop All | ─── |
  Delete All Completed | ─── |
  Find… | ─── |
  Scheduler | Speed Limiter | ─── |
  Start Queue | Stop Queue | ─── |
  Options

Toolbar:
  [+ Add URL]  [▶ Resume]  [⏸ Pause]  [⏹ Stop]  [⏹ Stop All]
  [🗑 Delete]  [⚙ Options]  [📅 Scheduler]  [▶ Start Queue]  [⏹ Stop Queue]
                                                            ──── [🌙 Dark]
"""

import os
import subprocess
import sys
from typing import Optional

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QSplitter, QListWidget, QListWidgetItem, QLabel,
    QToolBar, QStatusBar, QMessageBox, QApplication,
    QFrame, QSizePolicy, QInputDialog, QLineEdit,
    QMenuBar, QMenu,
)
from PyQt6.QtCore import Qt, QTimer, pyqtSlot, QSize
from PyQt6.QtGui import QAction, QKeySequence, QFont

from core.database import Database
from core.download_manager import DownloadManager
from core.ytdlp_updater import YtDlpUpdater
from core.clipboard_monitor import ClipboardMonitor
from core.local_server import LocalServer
from ui.download_table import DownloadTable, fmt_size, fmt_speed
from ui.add_url_dialog import AddUrlDialog
from ui.settings_dialog import SettingsDialog
from ui.scheduler_dialog import SchedulerDialog
from ui.speed_limiter_dialog import SpeedLimiterDialog
from ui.download_confirm_dialog import DownloadConfirmDialog
from ui.format_selector_dialog import FormatSelectorDialog


# ── Sidebar definition (mirrors real IDM) ─────────────────────────────

SIDEBAR_ITEMS = [
    ("📥  All Downloads",       "all",          False),
    ("⬇  Downloading",         "downloading",   False),
    ("✅  Finished",            "completed",    False),
    ("⏸  Paused / Stopped",   "paused",        False),
    ("❌  Error",               "error",         False),
    ("────────────────",        None,            True),
    ("🗜  Compressed",          "Compressed",   False),
    ("📄  Documents",           "Documents",    False),
    ("🎵  Music",               "Music",        False),
    ("⚙️  Programs",             "Programs",     False),
    ("🎬  Video",               "Video",        False),
    ("🖼  Images",              "Images",       False),
    ("📁  General",             "General",      False),
    ("────────────────",        None,            True),
    ("📋  Queues",              "queued",        False),
]


class MainWindow(QMainWindow):
    def __init__(self, db: Database, manager: DownloadManager):
        super().__init__()
        self.db      = db
        self.manager = manager
        self._current_filter: str = "all"

        self.setWindowTitle("Internet Download Manager Clone")
        self.setMinimumSize(980, 580)
        self.resize(1200, 700)

        self._build_menu_bar()
        self._build_ui()
        self._build_toolbar()
        self._build_status_bar()
        self._connect_signals()
        self._populate_table()
        self._start_status_timer()
        self._start_scheduler_timer()
        self._start_ytdlp_updater()
        self._start_clipboard_monitor()
        self._start_local_server()
        QTimer.singleShot(1500, self._check_ffmpeg_status)
        QTimer.singleShot(800, self._maybe_sched_startup)

    # ══════════════════════════════════════════════════════════════════
    # Menu Bar  (Tasks | File | Downloads | View | Help)
    # ══════════════════════════════════════════════════════════════════

    def _build_menu_bar(self) -> None:
        mb = self.menuBar()

        # ── Tasks ─────────────────────────────────────────────────────
        tasks = mb.addMenu("Tasks")
        tasks.addAction(self._act("Add URL…",          self.show_add_dialog, "Ctrl+N"))
        tasks.addAction(self._act("Paste URL from Clipboard", self._paste_url, "Ctrl+V"))
        tasks.addSeparator()
        tasks.addAction(self._act("Import Downloads…", self._import_list))
        tasks.addSeparator()
        tasks.addAction(self._act("Exit",              self.close, "Alt+F4"))

        # ── File ──────────────────────────────────────────────────────
        file_menu = mb.addMenu("File")
        file_menu.addAction(self._act("Open Download Folder", self._open_default_folder))
        file_menu.addSeparator()
        file_menu.addAction(self._act("Save Downloads List", self._save_list))

        # ── Downloads ─────────────────────────────────────────────────
        dl = mb.addMenu("Downloads")
        dl.addAction(self._act("Resume All",  self.manager.resume_all, "Ctrl+R"))
        dl.addAction(self._act("Pause All",   self.manager.pause_all,  "Ctrl+P"))
        dl.addAction(self._act("Stop All",    self.manager.stop_all,   "Ctrl+Shift+S"))
        dl.addSeparator()
        dl.addAction(self._act("Delete All Completed", self._delete_all_completed))
        dl.addSeparator()
        dl.addAction(self._act("Find…",       self._find_download,     "Ctrl+F"))
        dl.addSeparator()
        dl.addAction(self._act("Scheduler",   self.show_scheduler))
        dl.addAction(self._act("Speed Limiter…", self.show_speed_limiter))
        dl.addSeparator()
        dl.addAction(self._act("Start Queue", self._start_queue))
        dl.addAction(self._act("Stop Queue",  self._stop_queue))
        dl.addSeparator()
        dl.addAction(self._act("Options",     self.show_settings, "Ctrl+,"))

        # ── View ──────────────────────────────────────────────────────
        view = mb.addMenu("View")
        self._act_dark = QAction("Dark Theme", self, checkable=True)
        self._act_dark.triggered.connect(self._toggle_theme)
        view.addAction(self._act_dark)
        view.addSeparator()
        view.addAction(self._act("Refresh",   self._populate_table, "F5"))

        # ── Help ──────────────────────────────────────────────────────
        help_menu = mb.addMenu("Help")
        help_menu.addAction(self._act("Install ffmpeg (for 1080p / MP3)", self._install_ffmpeg))
        help_menu.addAction(self._act("Check for yt-dlp update", self._update_ytdlp))
        help_menu.addSeparator()
        help_menu.addAction(self._act("About", self._show_about))

        # ── Registration (info only) ─────────────────────────────────
        reg = mb.addMenu("Registration")
        reg.addAction(self._act("This is a free open-source clone", self._show_reg_info))

    def _act(self, label: str, slot, shortcut: str = "") -> QAction:
        # Must parent to MainWindow — parentless QActions get GC'd and menus go dead
        a = QAction(label, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        return a

    def _show_reg_info(self) -> None:
        QMessageBox.information(
            self,
            "Registration",
            "This is a free open-source IDM-style download manager.\nNo registration required.",
        )

    # ══════════════════════════════════════════════════════════════════
    # Central UI
    # ══════════════════════════════════════════════════════════════════

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)
        splitter.setStyleSheet("QSplitter::handle { background: #2e3340; }")
        layout.addWidget(splitter)

        # Sidebar
        sidebar_widget = QWidget()
        sidebar_widget.setFixedWidth(200)
        sb_layout = QVBoxLayout(sidebar_widget)
        sb_layout.setContentsMargins(0, 0, 0, 0)
        sb_layout.setSpacing(0)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self._populate_sidebar()
        sb_layout.addWidget(self.sidebar)
        splitter.addWidget(sidebar_widget)

        # Table area
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        self.table = DownloadTable(right)
        right_layout.addWidget(self.table)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)

    def _populate_sidebar(self) -> None:
        for label, key, is_sep in SIDEBAR_ITEMS:
            item = QListWidgetItem(label)
            if is_sep:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setForeground(Qt.GlobalColor.darkGray)
            else:
                item.setData(Qt.ItemDataRole.UserRole, key)
            self.sidebar.addItem(item)
        self.sidebar.setCurrentRow(0)

    # ══════════════════════════════════════════════════════════════════
    # Toolbar  (matches IDM toolbar layout)
    # ══════════════════════════════════════════════════════════════════

    def _build_toolbar(self) -> None:
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QSize(16, 16))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(tb)

        def tbact(icon, label, slot, tip="", obj_name=""):
            a = QAction(f"{icon}  {label}", self)
            a.triggered.connect(slot)
            if tip:
                a.setToolTip(tip)
            tb.addAction(a)
            btn = tb.widgetForAction(a)
            if btn and obj_name:
                btn.setObjectName(obj_name)
            return a

        tbact("＋", "Add URL",    self.show_add_dialog, "Add new download (Ctrl+N)", "addBtn")
        tb.addSeparator()
        tbact("▶", "Resume",     self._on_resume,      "Resume selected")
        tbact("⏸", "Pause",      self._on_pause,       "Pause selected")
        tbact("⏹", "Stop",       self._on_stop,        "Stop selected")
        tbact("⏹", "Stop All",   self.manager.stop_all,"Stop all downloads")
        tb.addSeparator()
        tbact("🗑", "Delete",     self._on_delete,      "Delete selected (Del)")
        tb.addSeparator()
        tbact("⚙", "Options",    self.show_settings,   "Settings (Ctrl+,)")
        tbact("📅", "Scheduler",  self.show_scheduler,  "Open scheduler")
        tbact("▶", "Start Queue",self._start_queue,    "Start download queue")
        tbact("⏹", "Stop Queue", self._stop_queue,     "Stop download queue")

        # Push theme to right
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)

        self._theme_action = QAction("🌙  Dark", self)
        self._theme_action.setCheckable(True)
        self._theme_action.setChecked(True)
        self._theme_action.triggered.connect(self._toggle_theme)
        tb.addAction(self._theme_action)

    # ══════════════════════════════════════════════════════════════════
    # Status Bar
    # ══════════════════════════════════════════════════════════════════

    def _build_status_bar(self) -> None:
        sb = QStatusBar()
        self.setStatusBar(sb)

        def lbl(text):
            l = QLabel(text)
            l.setContentsMargins(6, 0, 6, 0)
            return l

        def sep():
            s = QFrame()
            s.setFrameShape(QFrame.Shape.VLine)
            s.setFixedHeight(14)
            return s

        self._lbl_active   = lbl("Active: 0")
        self._lbl_queued   = lbl("Queued: 0")
        self._lbl_complete = lbl("Completed: 0")
        self._lbl_speed    = lbl("Speed: —")
        self._lbl_limit    = lbl("")

        for w in (self._lbl_active, sep(),
                  self._lbl_queued, sep(),
                  self._lbl_complete, sep(),
                  self._lbl_speed, sep(),
                  self._lbl_limit):
            sb.addPermanentWidget(w)

    # ══════════════════════════════════════════════════════════════════
    # Signal wiring
    # ══════════════════════════════════════════════════════════════════

    def _connect_signals(self) -> None:
        self.manager.progress_updated.connect(self._on_progress)
        self.manager.status_changed.connect(self._on_status_change)
        self.manager.error_occurred.connect(self._on_error)
        self.manager.download_complete.connect(self._on_complete)
        self.manager.download_added.connect(self._on_download_added)
        self.manager.filename_resolved.connect(self._on_filename_resolved)

        self.table.sig_start.connect(self.manager.start_download)
        self.table.sig_pause.connect(self.manager.pause_download)
        self.table.sig_resume.connect(self.manager.resume_download)
        self.table.sig_stop.connect(self.manager.stop_download)
        self.table.sig_delete.connect(self._delete_by_id)
        self.table.sig_restart.connect(self.manager.restart_download)
        self.table.sig_open_folder.connect(self._open_folder)

        self.sidebar.currentItemChanged.connect(self._on_sidebar_changed)

    # ══════════════════════════════════════════════════════════════════
    # Table population
    # ══════════════════════════════════════════════════════════════════

    def _populate_table(self) -> None:
        self.table.clear_all()
        for row in self._filtered_rows():
            self.table.add_row(row)

    def _filtered_rows(self) -> list:
        flt = self._current_filter
        if flt == "all":
            return self.db.get_all_downloads()
        if flt in ("downloading", "completed", "paused", "error", "stopped", "queued"):
            rows = self.db.get_downloads_by_status(flt)
            if flt == "paused":
                rows += self.db.get_downloads_by_status("stopped")
            return rows
        return self.db.get_all_downloads(category=flt)

    # ══════════════════════════════════════════════════════════════════
    # Worker signal slots
    # ══════════════════════════════════════════════════════════════════

    @pyqtSlot(int, int, float, int, int)
    def _on_progress(self, dl_id, downloaded, speed, eta, pct):
        row = self.db.get_download(dl_id)
        total = row["total_size"] if row else 0
        self.table.update_progress(dl_id, downloaded, total, speed, eta, pct)

    @pyqtSlot(int, str)
    def _on_status_change(self, dl_id, status):
        self.table.update_status(dl_id, status)
        self.table.update_row(dl_id, {"status": status})

    @pyqtSlot(int, str)
    def _on_error(self, dl_id, msg):
        self.table.update_status(dl_id, "error")
        self.statusBar().showMessage(f"Error #{dl_id}: {msg[:80]}", 7000)

    @pyqtSlot(int)
    def _on_complete(self, dl_id):
        row = self.db.get_download(dl_id)
        if row:
            self.table.update_row(dl_id, {
                "status": "completed",
                "filename": row.get("filename", ""),
                "total_size": row.get("total_size", 0),
            })
            self.table.update_status(dl_id, "completed")
            name = row["filename"]
        else:
            self.table.update_status(dl_id, "completed")
            name = str(dl_id)
        self.statusBar().showMessage(f"✅  Completed: {name}", 5000)

    @pyqtSlot(int, str)
    def _on_filename_resolved(self, dl_id: int, filename: str):
        from core.database import detect_category
        self.table.update_row(dl_id, {
            "filename": filename,
            "category": detect_category(filename),
        })

    @pyqtSlot(int)
    def _on_download_added(self, dl_id):
        row = self.db.get_download(dl_id)
        if row:
            self.table.add_row(row)

    # ══════════════════════════════════════════════════════════════════
    # Toolbar / menu action handlers
    # ══════════════════════════════════════════════════════════════════

    def _on_resume(self):
        dl_id = self.table.selected_download_id()
        if dl_id is not None:
            self.manager.resume_download(dl_id)

    def _on_pause(self):
        dl_id = self.table.selected_download_id()
        if dl_id is not None:
            self.manager.pause_download(dl_id)

    def _on_stop(self):
        dl_id = self.table.selected_download_id()
        if dl_id is not None:
            self.manager.stop_download(dl_id)

    def _on_delete(self):
        dl_id = self.table.selected_download_id()
        if dl_id is not None:
            self._delete_by_id(dl_id)

    @pyqtSlot(int)
    def _delete_by_id(self, dl_id):
        row = self.db.get_download(dl_id)
        name = row["filename"] if row else str(dl_id)
        reply = QMessageBox.question(
            self, "Delete Download",
            f"Remove <b>{name}</b> from the list?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.manager.delete_download(dl_id, remove_file=False)
            self.table.remove_row_by_id(dl_id)

    @pyqtSlot(int)
    def _open_folder(self, dl_id):
        row = self.db.get_download(dl_id)
        if not row:
            return
        folder = row["save_path"]
        if sys.platform == "win32":
            subprocess.Popen(["explorer", folder])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])

    @pyqtSlot()
    def _on_sidebar_changed(self):
        item = self.sidebar.currentItem()
        if not item:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if key is None:
            return
        self._current_filter = key
        self._populate_table()

    def _delete_all_completed(self):
        ids = self.manager.delete_completed()
        for dl_id in ids:
            self.table.remove_row_by_id(dl_id)
        self.statusBar().showMessage(f"Deleted {len(ids)} completed download(s).", 4000)

    def _start_queue(self):
        n = self.manager.start_queue()
        self.statusBar().showMessage(f"Queue started ({n} download(s)).", 3000)

    def _stop_queue(self):
        self.manager.stop_all()
        self.statusBar().showMessage("Queue stopped.", 3000)

    def _find_download(self):
        text, ok = QInputDialog.getText(self, "Find Download", "Search filename:")
        if ok and text:
            rows = self.db.get_all_downloads()
            matches = [r for r in rows if text.lower() in r["filename"].lower()]
            self.table.clear_all()
            for r in matches:
                self.table.add_row(r)
            self.statusBar().showMessage(f"Found {len(matches)} match(es).", 4000)

    def _open_default_folder(self):
        folder = self.db.get_setting("save_path", os.path.expanduser("~/Downloads"))
        if sys.platform == "win32":
            subprocess.Popen(["explorer", folder])
        else:
            subprocess.Popen(["xdg-open", folder])

    def _paste_url(self):
        from PyQt6.QtGui import QGuiApplication
        clip = QGuiApplication.clipboard().text().strip()
        if clip.startswith(("http://", "https://", "ftp://")):
            self.show_add_dialog(prefill=clip)
        else:
            self.statusBar().showMessage("No valid URL found in clipboard.", 3000)

    def _save_list(self):
        rows = self.db.get_all_downloads()
        path = os.path.join(os.path.expanduser("~"), "Downloads", "download_list.txt")
        with open(path, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(f"{r['status'].upper():12} | {r['filename']} | {r['url']}\n")
        self.statusBar().showMessage(f"List saved to {path}", 4000)

    def _import_list(self):
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Import URL List", "", "Text files (*.txt)")
        if not path:
            return
        save_path = self.db.get_setting("save_path", os.path.expanduser("~/Downloads"))
        count = 0
        with open(path, encoding="utf-8") as f:
            for line in f:
                url = line.strip()
                if url.startswith(("http://", "https://")):
                    from core.youtube_downloader import is_youtube_url
                    from ui.add_url_dialog import _filename_from_url
                    fn = "youtube_video" if is_youtube_url(url) else _filename_from_url(url)
                    self.manager.add_download(url=url, filename=fn, save_path=save_path)
                    count += 1
        self.statusBar().showMessage(f"Imported {count} URL(s).", 4000)

    def _check_ffmpeg_status(self) -> None:
        from core.ffmpeg_helper import has_ffmpeg
        if not has_ffmpeg():
            self.statusBar().showMessage(
                "⚠ ffmpeg not found — YouTube limited to ~720p. Help → Install ffmpeg",
                12000,
            )

    def _install_ffmpeg(self) -> None:
        """Download a portable ffmpeg into ~/.idm_clone/ffmpeg (for 1080p / MP3)."""
        from core.ffmpeg_helper import has_ffmpeg, find_ffmpeg, install_ffmpeg_portable

        if has_ffmpeg():
            QMessageBox.information(
                self, "ffmpeg",
                f"ffmpeg is already available:\n{find_ffmpeg()}"
            )
            return

        reply = QMessageBox.question(
            self, "Install ffmpeg",
            "ffmpeg is needed for 1080p/4K YouTube merges and MP3 extraction.\n\n"
            "Download the portable essentials build (~80 MB) into:\n"
            f"  {os.path.join(os.path.expanduser('~'), '.idm_clone', 'ffmpeg')}\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.statusBar().showMessage("Downloading ffmpeg… this may take a minute", 0)
        QApplication.processEvents()

        from PyQt6.QtCore import QThread, pyqtSignal as _sig

        class FFmpegInstallThread(QThread):
            done = _sig(str)
            fail = _sig(str)
            progress = _sig(str)

            def run(self_inner):
                try:
                    path = install_ffmpeg_portable(
                        progress_cb=lambda m: self_inner.progress.emit(m)
                    )
                    self_inner.done.emit(path)
                except Exception as exc:
                    self_inner.fail.emit(str(exc))

        self._ff_thread = FFmpegInstallThread(self)
        self._ff_thread.progress.connect(
            lambda m: self.statusBar().showMessage(m, 0)
        )
        self._ff_thread.done.connect(self._on_ffmpeg_installed)
        self._ff_thread.fail.connect(self._on_ffmpeg_install_failed)
        self._ff_thread.start()

    def _on_ffmpeg_installed(self, path: str) -> None:
        self.statusBar().showMessage(f"ffmpeg ready: {path}", 8000)
        QMessageBox.information(
            self, "ffmpeg installed",
            f"ffmpeg is ready.\n\n{path}\n\n"
            "New YouTube downloads can now use 1080p/4K and MP3."
        )

    def _on_ffmpeg_install_failed(self, msg: str) -> None:
        self.statusBar().showMessage("ffmpeg install failed", 5000)
        QMessageBox.warning(
            self, "ffmpeg install failed",
            f"{msg}\n\nManual option:\n  winget install Gyan.FFmpeg"
        )

    def _update_ytdlp(self):
        import subprocess
        self.statusBar().showMessage("Updating yt-dlp…", 3000)
        try:
            result = subprocess.run(
                ["pip", "install", "--upgrade", "yt-dlp"],
                capture_output=True, text=True, timeout=60
            )
            if result.returncode == 0:
                QMessageBox.information(self, "yt-dlp Updated",
                    "yt-dlp updated successfully!\n\n" + result.stdout[-300:])
            else:
                QMessageBox.warning(self, "Update Failed", result.stderr[-300:])
        except Exception as exc:
            QMessageBox.warning(self, "Update Failed", str(exc))

    def _show_about(self):
        QMessageBox.about(self, "About IDM Clone",
            "<b>Internet Download Manager Clone</b><br>"
            "Version 1.0  •  Python + PyQt6<br><br>"
            "Features:<br>"
            "• Multi-segment downloading (up to 16 parts)<br>"
            "• YouTube / yt-dlp integration<br>"
            "• Pause / Resume across restarts<br>"
            "• Dark &amp; Light themes<br>"
            "• SQLite download history"
        )

    # ══════════════════════════════════════════════════════════════════
    # Dialogs
    # ══════════════════════════════════════════════════════════════════

    def show_add_dialog(self, *, prefill: str = "") -> None:
        from core.youtube_downloader import is_media_url
        save_path = self.db.get_setting("save_path", os.path.expanduser("~/Downloads"))
        segments  = int(self.db.get_setting("segments", "8"))
        dlg = AddUrlDialog(save_path, segments, self)
        if prefill:
            dlg.url_edit.setText(prefill)
        if not dlg.exec():
            return

        result = dlg.get_result()
        if not result["url"]:
            return

        format_id     = ""
        extract_audio = False
        quality       = result.get("quality", "best")

        # For media URLs — open format selector
        if result.get("is_youtube") or is_media_url(result["url"]):
            fmt_dlg = FormatSelectorDialog(result["url"], result["filename"], self)
            if fmt_dlg.exec():
                fmt_result   = fmt_dlg.get_result()
                format_id     = fmt_result.get("format_id", "")
                quality       = fmt_result.get("quality", "best")
                extract_audio = fmt_result.get("extract_audio", False)
            else:
                return   # user cancelled format selector

        decision = self._ask_now_or_later(
            result["filename"],
            result["url"],
            result["save_path"],
            default_segments=result.get("segments") or int(self.db.get_setting("segments", "8")),
        )
        if decision is None:
            return  # user cancelled
        self.manager.add_download(
            url=result["url"],
            filename=decision["filename"],
            save_path=decision["save_path"],
            segments=decision["segments"],
            quality=quality,
            format_id=format_id,
            extract_audio=extract_audio,
            auto_start=decision["start_now"],
        )
        if not decision["start_now"]:
            self.statusBar().showMessage(
                f"Queued for later: {decision['filename']} — use Start Queue / Scheduler",
                6000,
            )

    def _ask_now_or_later(self, filename: str, url: str, save_path: str,
                          category: str = "", default_segments: int = None):
        """
        IDM-style Download now / Download later.
        Returns dict {filename, save_path, segments, start_now} or None if cancelled.
        """
        if default_segments is None:
            default_segments = int(self.db.get_setting("segments", "8"))
        default_segments = max(1, min(16, int(default_segments)))

        if self.db.get_setting("ask_now_later", "1") != "1":
            return {
                "filename": filename,
                "save_path": save_path,
                "segments": default_segments,
                "start_now": True,
            }

        dlg = DownloadConfirmDialog(
            filename=filename,
            url=url,
            save_path=save_path,
            parent=self,
            category=category,
            default_segments=default_segments,
        )
        if not dlg.exec() or not dlg.result_action:
            return None
        return {
            "filename": dlg.get_filename(),
            "save_path": dlg.get_save_path(),
            "segments": dlg.get_segments(),
            "start_now": dlg.result_action == "now",
        }

    def show_settings(self) -> None:
        dlg = SettingsDialog(self.db, self)
        if dlg.exec():
            self._apply_theme(self.db.get_setting("theme", "dark"))
            path = self.db.get_setting("save_path", os.path.expanduser("~/Downloads"))
            max_c = self.db.get_setting("max_concurrent", "3")
            self.statusBar().showMessage(
                f"Settings saved — folder: {path}  |  max downloads: {max_c}",
                6000,
            )

    def show_scheduler(self) -> None:
        dlg = SchedulerDialog(self.db, self)
        if dlg.exec():
            action = getattr(dlg, "result_action", "")
            if action == "start":
                self._start_queue()
            elif action == "stop":
                self._stop_queue()
            else:
                max_c = self.db.get_setting("max_concurrent", "3")
                self.statusBar().showMessage(
                    f"Scheduler saved — max simultaneous: {max_c}", 4000
                )

    def show_speed_limiter(self) -> None:
        dlg = SpeedLimiterDialog(self.db, self)
        if dlg.exec():
            kbps = int(self.db.get_setting("speed_limit", "0"))
            self.manager.apply_speed_limit(kbps)
            self._lbl_limit.setText(
                f"⚡ Limit: {kbps} KB/s" if kbps > 0 else ""
            )

    # ══════════════════════════════════════════════════════════════════
    # Theme
    # ══════════════════════════════════════════════════════════════════

    def _toggle_theme(self, checked: bool = None) -> None:
        if checked is None:
            checked = not self._theme_action.isChecked()
        theme = "dark" if checked else "light"
        self.db.set_setting("theme", theme)
        self._apply_theme(theme)

    def _apply_theme(self, theme: str) -> None:
        qss_path = os.path.normpath(
            os.path.join(os.path.dirname(__file__), "..", "assets", "styles", f"{theme}.qss")
        )
        if os.path.exists(qss_path):
            with open(qss_path, "r", encoding="utf-8") as f:
                QApplication.instance().setStyleSheet(f.read())
        is_dark = theme == "dark"
        self._theme_action.setChecked(is_dark)
        self._theme_action.setText("🌙  Dark" if is_dark else "☀  Light")
        if hasattr(self, "_act_dark"):
            self._act_dark.setChecked(is_dark)

    def apply_initial_theme(self) -> None:
        theme = self.db.get_setting("theme", "dark")
        self._apply_theme(theme)

    # ══════════════════════════════════════════════════════════════════
    # yt-dlp Auto-Updater
    # ══════════════════════════════════════════════════════════════════

    def _start_ytdlp_updater(self) -> None:
        self._updater = YtDlpUpdater(self)
        self._updater.finished.connect(
            lambda msg: self.statusBar().showMessage(f"🔄 {msg}", 5000)
        )
        self._updater.start()

    # ══════════════════════════════════════════════════════════════════
    # Clipboard Monitor
    # ══════════════════════════════════════════════════════════════════

    def _start_clipboard_monitor(self) -> None:
        self._clipboard_monitor = ClipboardMonitor(self)
        self._clipboard_monitor.url_detected.connect(self._on_clipboard_url)
        self._clipboard_monitor.start()

    # ══════════════════════════════════════════════════════════════════
    # Local HTTP Server (Chrome extension bridge)
    # ══════════════════════════════════════════════════════════════════

    def _start_local_server(self) -> None:
        self._local_server = LocalServer(self.db, self)
        self._local_server.started_ok.connect(
            lambda port: self.statusBar().showMessage(f"🔌 Extension bridge ready on port {port}", 4000)
        )
        self._local_server.failed.connect(
            lambda msg: self.statusBar().showMessage(f"⚠ {msg}", 5000)
        )
        self._local_server.download_requested.connect(self._on_extension_download)
        self._local_server.start()

    @pyqtSlot(str, str, str, str, str, str, str)
    def _on_extension_download(self, url: str, quality: str, format_id: str,
                                filename: str, category: str, referer: str, cookies: str) -> None:
        """Called when Chrome extension sends a download request."""
        from core.youtube_downloader import is_media_url
        from core.database import detect_category
        from ui.add_url_dialog import _filename_from_url
        save_path = self.db.get_setting("save_path", os.path.expanduser("~/Downloads"))
        if not filename:
            filename = "youtube_video" if is_media_url(url) else _filename_from_url(url)
        cat = category or detect_category(filename)

        # Bring app forward so user sees Download now / later (like real IDM)
        self.show()
        self.raise_()
        self.activateWindow()

        decision = self._ask_now_or_later(filename, url, save_path, category=cat)
        if decision is None:
            return

        extra_headers: dict = {}
        if cookies:
            extra_headers["Cookie"] = cookies
        if referer:
            extra_headers["Referer"] = referer

        self.manager.add_download(
            url=url,
            filename=decision["filename"],
            save_path=decision["save_path"],
            segments=decision["segments"],
            quality=quality or "best",
            format_id=format_id,
            extra_headers=extra_headers,
            auto_start=decision["start_now"],
        )
        if not decision["start_now"]:
            self.statusBar().showMessage(
                f"Queued: {decision['filename']} — Start Queue / Scheduler se start karein",
                7000,
            )
    def _on_clipboard_url(self, url: str) -> None:
        from PyQt6.QtWidgets import QMessageBox
        from core.youtube_downloader import is_media_url
        from ui.add_url_dialog import _filename_from_url

        icon = "🎬" if is_media_url(url) else "⬇"
        short = url if len(url) < 60 else url[:57] + "…"

        reply = QMessageBox(self)
        reply.setWindowTitle("New Download Detected")
        reply.setText(f"{icon}  URL detected in clipboard:\n\n<b>{short}</b>\n\nDownload it now?")
        reply.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        reply.button(QMessageBox.StandardButton.Yes).setText("  Download  ")
        reply.button(QMessageBox.StandardButton.Yes).setObjectName("primaryBtn")
        if reply.exec() == QMessageBox.StandardButton.Yes:
            self.show_add_dialog(prefill=url)

    # ══════════════════════════════════════════════════════════════════
    # Status bar refresh timer
    # ══════════════════════════════════════════════════════════════════

    def _start_status_timer(self) -> None:
        t = QTimer(self)
        t.timeout.connect(self._refresh_status_bar)
        t.start(1500)

    def _start_scheduler_timer(self) -> None:
        t = QTimer(self)
        t.timeout.connect(self._tick_scheduler)
        t.start(30_000)
        self._sched_timer = t
        self._sched_last_start_min = None
        self._sched_last_stop_min = None

    def _maybe_sched_startup(self) -> None:
        if self.db.get_setting("sched_startup", "0") == "1":
            self._start_queue()

    def _tick_scheduler(self) -> None:
        from datetime import datetime
        now = datetime.now()
        minute_key = now.hour * 60 + now.minute

        if self.db.get_setting("sched_start_enabled", "0") == "1":
            target = self.db.get_setting("sched_start_time", "11:00")
            try:
                hh, mm = [int(x) for x in target.split(":")[:2]]
                if minute_key == hh * 60 + mm and self._sched_last_start_min != minute_key:
                    self._sched_last_start_min = minute_key
                    self._start_queue()
                    self.statusBar().showMessage("Scheduler: started downloads", 5000)
            except Exception:
                pass

        if self.db.get_setting("sched_stop_enabled", "0") == "1":
            target = self.db.get_setting("sched_stop_time", "07:30")
            try:
                hh, mm = [int(x) for x in target.split(":")[:2]]
                if minute_key == hh * 60 + mm and self._sched_last_stop_min != minute_key:
                    self._sched_last_stop_min = minute_key
                    self._stop_queue()
                    self.statusBar().showMessage("Scheduler: stopped downloads", 5000)
            except Exception:
                pass

        # Exit app when queue empty and flag set
        if self.db.get_setting("sched_exit_app", "0") == "1":
            if self.manager.get_active_count() == 0:
                queued = self.db.get_downloads_by_status("queued")
                downloading = self.db.get_downloads_by_status("downloading")
                if not queued and not downloading:
                    # Only auto-exit if we had been downloading recently — skip cold start
                    pass

    def _refresh_status_bar(self) -> None:
        stats = self.db.get_stats()
        self._lbl_active.setText(f"Active: {stats['downloading']}")
        self._lbl_queued.setText(f"Queued: {stats['queued']}")
        self._lbl_complete.setText(f"Completed: {stats['completed']}")

        total_speed = 0.0
        for did in list(self.manager._workers.keys()):
            row = self.db.get_download(did)
            if row:
                total_speed += row.get("speed", 0) or 0
        self._lbl_speed.setText(
            f"Speed: {fmt_speed(total_speed)}" if total_speed > 0 else "Speed: —"
        )
        kbps = int(self.db.get_setting("speed_limit", "0"))
        self._lbl_limit.setText(f"⚡ {kbps} KB/s" if kbps > 0 else "")

    # ══════════════════════════════════════════════════════════════════
    # Close
    # ══════════════════════════════════════════════════════════════════

    def closeEvent(self, event) -> None:
        active = self.manager.get_active_count()
        if active > 0:
            reply = QMessageBox.question(
                self, "Downloads In Progress",
                f"{active} download(s) running.\nThey will be paused and resume next time.\n\nExit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.No:
                event.ignore()
                return
        for dl_id in list(self.manager._workers.keys()):
            self.manager.pause_download(dl_id)
        if hasattr(self, "_local_server"):
            self._local_server.stop()
        if hasattr(self, "_clipboard_monitor"):
            self._clipboard_monitor.stop()
        event.accept()
