"""
DownloadConfirmDialog – IDM-style 'Download File Info' prompt.

Buttons:
  Download now   → start immediately (respects max concurrent)
  Download later → add to queue (status=queued, not started)
  Cancel         → discard
"""

import os

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QFileDialog, QFrame, QSpinBox,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont


class DownloadConfirmDialog(QDialog):
    """Returns: 'now' | 'later' | '' (cancel) via result_action."""

    def __init__(
        self,
        filename: str,
        url: str,
        save_path: str,
        parent=None,
        *,
        category: str = "",
        size_hint: str = "",
        default_segments: int = 8,
    ):
        super().__init__(parent)
        self.result_action = ""
        self.setWindowTitle("Download File Info")
        self.setMinimumWidth(520)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        title = QLabel("Download file")
        title.setObjectName("dialogTitle")
        f = QFont()
        f.setPointSize(12)
        f.setBold(True)
        title.setFont(f)
        root.addWidget(title)

        hint = QLabel(
            "Download now — start immediately.\n"
            "Download later — put in queue (Scheduler / Start Queue)."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        root.addWidget(hint)

        div = QFrame()
        div.setFrameShape(QFrame.Shape.HLine)
        div.setObjectName("divider")
        root.addWidget(div)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.filename_edit = QLineEdit(filename or "download")
        form.addRow("File name:", self.filename_edit)

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit(save_path or os.path.expanduser("~/Downloads"))
        path_row.addWidget(self.path_edit)
        browse = QPushButton("…")
        browse.setFixedWidth(36)
        browse.clicked.connect(self._browse)
        path_row.addWidget(browse)
        form.addRow("Save to:", path_row)

        self.segments_spin = QSpinBox()
        self.segments_spin.setRange(1, 16)
        self.segments_spin.setValue(max(1, min(16, int(default_segments or 8))))
        self.segments_spin.setSuffix(" parts")
        form.addRow("Download connections:", self.segments_spin)

        if category:
            form.addRow("Category:", QLabel(category))
        if size_hint:
            form.addRow("Size:", QLabel(size_hint))

        url_lbl = QLabel(url if len(url) < 90 else url[:87] + "…")
        url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_lbl.setWordWrap(True)
        form.addRow("URL:", url_lbl)

        root.addLayout(form)
        root.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()

        later_btn = QPushButton("Download later")
        later_btn.clicked.connect(self._later)
        now_btn = QPushButton("Download now")
        now_btn.setObjectName("primaryBtn")
        now_btn.setDefault(True)
        now_btn.clicked.connect(self._now)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)

        for b in (later_btn, now_btn, cancel_btn):
            btns.addWidget(b)
        root.addLayout(btns)

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Save folder", self.path_edit.text())
        if path:
            self.path_edit.setText(path)

    def _now(self) -> None:
        self.result_action = "now"
        self.accept()

    def _later(self) -> None:
        self.result_action = "later"
        self.accept()

    def get_filename(self) -> str:
        return self.filename_edit.text().strip() or "download"

    def get_save_path(self) -> str:
        return self.path_edit.text().strip() or os.path.expanduser("~/Downloads")

    def get_segments(self) -> int:
        return int(self.segments_spin.value())
