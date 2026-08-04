"""
DownloadTable – a QTableWidget subclass with:
 • Inline progress bars rendered via a custom delegate
 • Human-readable size / speed / ETA cells
 • Colour-coded status badges
 • Right-click context menu
"""

from typing import Dict, Any, Optional

from PyQt6.QtWidgets import (
    QTableWidget, QTableWidgetItem, QHeaderView,
    QProgressBar, QMenu, QAbstractItemView, QWidget,
    QHBoxLayout, QLabel, QSizePolicy,
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize
from PyQt6.QtGui import QColor, QFont, QIcon, QAction

# Column indices
COL_ICON     = 0
COL_FILENAME = 1
COL_SIZE     = 2
COL_STATUS   = 3
COL_PROGRESS = 4
COL_SPEED    = 5
COL_ETA      = 6
COL_CATEGORY = 7

HEADERS = ["", "File Name", "Size", "Status", "Progress", "Speed", "ETA", "Category"]

STATUS_COLORS = {
    "downloading": "#4CAF50",
    "queued":      "#2196F3",
    "paused":      "#FF9800",
    "completed":   "#00BCD4",
    "error":       "#F44336",
    "stopped":     "#9E9E9E",
    "merging":     "#AB47BC",
}

CATEGORY_ICONS = {
    "Video":      "🎬",
    "Music":      "🎵",
    "Documents":  "📄",
    "Compressed": "🗜",
    "Programs":   "⚙️",
    "Images":     "🖼",
    "General":    "📁",
}


# ---------------------------------------------------------------------------
# Helper formatters
# ---------------------------------------------------------------------------

def fmt_size(n: int) -> str:
    if n <= 0:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def fmt_speed(bps: float) -> str:
    if bps <= 0:
        return "—"
    return fmt_size(int(bps)) + "/s"


def fmt_eta(seconds: int) -> str:
    if seconds <= 0:
        return "—"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        m, s = divmod(seconds, 60)
        return f"{m}m {s:02d}s"
    h, rem = divmod(seconds, 3600)
    m, _ = divmod(rem, 60)
    return f"{h}h {m:02d}m"


# ---------------------------------------------------------------------------
# Status badge widget
# ---------------------------------------------------------------------------

class StatusBadge(QWidget):
    def __init__(self, status: str, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        self.label = QLabel(status.capitalize())
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        color = STATUS_COLORS.get(status, "#9E9E9E")
        self.label.setStyleSheet(
            f"color: {color}; font-weight: 600; font-size: 11px; border: 1px solid {color};"
            f"border-radius: 8px; padding: 1px 6px;"
        )
        layout.addWidget(self.label)

    def update_status(self, status: str) -> None:
        self.label.setText(status.capitalize())
        color = STATUS_COLORS.get(status, "#9E9E9E")
        self.label.setStyleSheet(
            f"color: {color}; font-weight: 600; font-size: 11px; border: 1px solid {color};"
            f"border-radius: 8px; padding: 1px 6px;"
        )


# ---------------------------------------------------------------------------
# DownloadTable
# ---------------------------------------------------------------------------

class DownloadTable(QTableWidget):
    # Emitted with download_id
    sig_start    = pyqtSignal(int)
    sig_pause    = pyqtSignal(int)
    sig_resume   = pyqtSignal(int)
    sig_stop     = pyqtSignal(int)
    sig_delete   = pyqtSignal(int)
    sig_restart  = pyqtSignal(int)
    sig_open_folder = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(0, len(HEADERS), parent)
        self._id_to_row: Dict[int, int] = {}     # download_id → row index
        self._row_to_id: Dict[int, int] = {}
        self._progress_bars: Dict[int, QProgressBar] = {}
        self._status_badges: Dict[int, StatusBadge] = {}
        self._setup_ui()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        self.setHorizontalHeaderLabels(HEADERS)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.verticalHeader().setVisible(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        hdr = self.horizontalHeader()
        hdr.setSectionResizeMode(COL_ICON,     QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(COL_FILENAME, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(COL_SIZE,     QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(COL_STATUS,   QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(COL_PROGRESS, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(COL_SPEED,    QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(COL_ETA,      QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(COL_CATEGORY, QHeaderView.ResizeMode.Fixed)

        self.setColumnWidth(COL_ICON,     36)
        self.setColumnWidth(COL_SIZE,    100)
        self.setColumnWidth(COL_STATUS,  110)
        self.setColumnWidth(COL_PROGRESS,150)
        self.setColumnWidth(COL_SPEED,    90)
        self.setColumnWidth(COL_ETA,      80)
        self.setColumnWidth(COL_CATEGORY, 90)
        self.setRowHeight(0, 40)   # default row height

    # ------------------------------------------------------------------
    # Row management
    # ------------------------------------------------------------------

    def add_row(self, row_data: Dict[str, Any]) -> None:
        dl_id = row_data["id"]
        if dl_id in self._id_to_row:
            self.update_row(dl_id, row_data)
            return

        row = self.rowCount()
        self.insertRow(row)
        self.setRowHeight(row, 40)

        self._id_to_row[dl_id] = row
        self._row_to_id[row] = dl_id

        # Icon
        cat = row_data.get("category", "General")
        icon_item = QTableWidgetItem(CATEGORY_ICONS.get(cat, "📁"))
        icon_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_item.setData(Qt.ItemDataRole.UserRole, dl_id)
        self.setItem(row, COL_ICON, icon_item)

        # Filename
        fname_item = QTableWidgetItem(row_data.get("filename", ""))
        fname_item.setData(Qt.ItemDataRole.UserRole, dl_id)
        self.setItem(row, COL_FILENAME, fname_item)

        # Size
        size_item = QTableWidgetItem(fmt_size(row_data.get("total_size", 0)))
        size_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        size_item.setData(Qt.ItemDataRole.UserRole, dl_id)
        self.setItem(row, COL_SIZE, size_item)

        # Status badge
        badge = StatusBadge(row_data.get("status", "queued"))
        self._status_badges[dl_id] = badge
        self.setCellWidget(row, COL_STATUS, badge)

        # Progress bar
        pb = QProgressBar()
        pb.setRange(0, 100)
        pb.setTextVisible(True)
        pb.setFormat("%p%")
        pct = self._calc_pct(row_data)
        pb.setValue(pct)
        self._progress_bars[dl_id] = pb
        self.setCellWidget(row, COL_PROGRESS, pb)

        # Speed
        speed_item = QTableWidgetItem(fmt_speed(row_data.get("speed", 0)))
        speed_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        speed_item.setData(Qt.ItemDataRole.UserRole, dl_id)
        self.setItem(row, COL_SPEED, speed_item)

        # ETA
        eta_item = QTableWidgetItem(fmt_eta(row_data.get("eta", 0)))
        eta_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        eta_item.setData(Qt.ItemDataRole.UserRole, dl_id)
        self.setItem(row, COL_ETA, eta_item)

        # Category
        cat_item = QTableWidgetItem(cat)
        cat_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        cat_item.setData(Qt.ItemDataRole.UserRole, dl_id)
        self.setItem(row, COL_CATEGORY, cat_item)

    def update_row(self, dl_id: int, data: Dict[str, Any]) -> None:
        row = self._id_to_row.get(dl_id)
        if row is None:
            return
        if "filename" in data:
            item = self.item(row, COL_FILENAME)
            if item:
                item.setText(data["filename"])
        if "total_size" in data:
            item = self.item(row, COL_SIZE)
            if item:
                item.setText(fmt_size(data["total_size"]))
        if "status" in data:
            badge = self._status_badges.get(dl_id)
            if badge:
                badge.update_status(data["status"])
        if "speed" in data:
            item = self.item(row, COL_SPEED)
            if item:
                item.setText(fmt_speed(data["speed"]))
        if "eta" in data:
            item = self.item(row, COL_ETA)
            if item:
                item.setText(fmt_eta(data["eta"]))
        if "category" in data:
            item = self.item(row, COL_CATEGORY)
            if item:
                item.setText(data["category"])
            icon = self.item(row, COL_ICON)
            if icon:
                icon.setText(CATEGORY_ICONS.get(data["category"], "📁"))

    def update_progress(self, dl_id: int, downloaded: int, total: int,
                        speed: float, eta: int, pct: int) -> None:
        row = self._id_to_row.get(dl_id)
        if row is None:
            return
        pb = self._progress_bars.get(dl_id)
        if pb:
            pb.setValue(pct)
        size_item = self.item(row, COL_SIZE)
        if size_item and total > 0:
            size_item.setText(f"{fmt_size(downloaded)} / {fmt_size(total)}")
        speed_item = self.item(row, COL_SPEED)
        if speed_item:
            speed_item.setText(fmt_speed(speed))
        eta_item = self.item(row, COL_ETA)
        if eta_item:
            eta_item.setText(fmt_eta(eta))

    def update_status(self, dl_id: int, status: str) -> None:
        badge = self._status_badges.get(dl_id)
        if badge:
            badge.update_status(status)
        if status == "completed":
            pb = self._progress_bars.get(dl_id)
            if pb:
                pb.setValue(100)
            row = self._id_to_row.get(dl_id)
            if row is not None:
                spd = self.item(row, COL_SPEED)
                if spd:
                    spd.setText("—")
                eta = self.item(row, COL_ETA)
                if eta:
                    eta.setText("—")

    def remove_row_by_id(self, dl_id: int) -> None:
        row = self._id_to_row.pop(dl_id, None)
        if row is None:
            return
        self.removeRow(row)
        self._progress_bars.pop(dl_id, None)
        self._status_badges.pop(dl_id, None)
        # Rebuild index maps after row shift
        self._id_to_row.clear()
        self._row_to_id.clear()
        for r in range(self.rowCount()):
            item = self.item(r, COL_ICON)
            if item:
                did = item.data(Qt.ItemDataRole.UserRole)
                self._id_to_row[did] = r
                self._row_to_id[r] = did

    def clear_all(self) -> None:
        self.setRowCount(0)
        self._id_to_row.clear()
        self._row_to_id.clear()
        self._progress_bars.clear()
        self._status_badges.clear()

    def selected_download_id(self) -> Optional[int]:
        rows = self.selectedItems()
        if not rows:
            return None
        row = rows[0].row()
        return self._row_to_id.get(row)

    # ------------------------------------------------------------------
    # Context menu
    # ------------------------------------------------------------------

    def _show_context_menu(self, pos) -> None:
        dl_id = self.selected_download_id()
        if dl_id is None:
            return

        row = self._id_to_row.get(dl_id)
        badge = self._status_badges.get(dl_id)
        status = badge.label.text().lower() if badge else ""

        menu = QMenu(self)
        if status == "downloading":
            menu.addAction("⏸  Pause",  lambda: self.sig_pause.emit(dl_id))
            menu.addAction("⏹  Stop",   lambda: self.sig_stop.emit(dl_id))
        elif status in ("paused", "stopped", "error"):
            menu.addAction("▶  Resume", lambda: self.sig_resume.emit(dl_id))
            menu.addAction("⏹  Stop",   lambda: self.sig_stop.emit(dl_id))
        elif status == "queued":
            menu.addAction("▶  Start",  lambda: self.sig_start.emit(dl_id))
            menu.addAction("⏹  Stop",   lambda: self.sig_stop.emit(dl_id))
        elif status == "completed":
            menu.addAction("📂  Open Folder", lambda: self.sig_open_folder.emit(dl_id))
            menu.addAction("🔄  Re-download", lambda: self.sig_restart.emit(dl_id))

        menu.addSeparator()
        menu.addAction("🗑  Delete",           lambda: self.sig_delete.emit(dl_id))
        menu.exec(self.mapToGlobal(pos))

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _calc_pct(data: Dict[str, Any]) -> int:
        total = data.get("total_size", 0)
        done  = data.get("downloaded", 0)
        if total <= 0:
            return 0
        return min(int(done * 100 / total), 100)
