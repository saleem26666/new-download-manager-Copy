"""
SettingsDialog – app-wide preferences backed by the Database settings table.
"""

import os

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QFileDialog,
    QComboBox, QFrame, QSpinBox, QDialogButtonBox,
    QTabWidget, QWidget, QCheckBox,
)
from PyQt6.QtCore import Qt

from core.database import Database


class SettingsDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Settings")
        self.setMinimumWidth(480)
        self.setModal(True)
        self._build_ui()
        self._load_settings()

    # ------------------------------------------------------------------
    # Build UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        tabs = QTabWidget()
        root.addWidget(tabs)

        # ---- Tab: General --------------------------------------------
        gen_tab = QWidget()
        gen_form = QFormLayout(gen_tab)
        gen_form.setSpacing(12)
        gen_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        path_row = QHBoxLayout()
        self.save_path_edit = QLineEdit()
        path_row.addWidget(self.save_path_edit)
        browse_btn = QPushButton("Browse…")
        browse_btn.setFixedWidth(80)
        browse_btn.clicked.connect(self._browse_save_path)
        path_row.addWidget(browse_btn)
        gen_form.addRow("Default save folder:", path_row)

        self.max_concurrent_spin = QSpinBox()
        self.max_concurrent_spin.setRange(1, 10)
        gen_form.addRow("Max simultaneous downloads:", self.max_concurrent_spin)

        self.auto_cat_cb = QCheckBox("Auto-sort completed files into category subfolders")
        gen_form.addRow("", self.auto_cat_cb)

        self.ask_now_later_cb = QCheckBox(
            "Ask Download now / Download later (IDM-style) before starting"
        )
        gen_form.addRow("", self.ask_now_later_cb)

        self.segments_combo = QComboBox()
        for n in range(1, 17):
            self.segments_combo.addItem(f"{n} parts", n)
        gen_form.addRow("Default segments per download (1–16):", self.segments_combo)

        tabs.addTab(gen_tab, "General")

        # ---- Tab: Appearance -----------------------------------------
        app_tab = QWidget()
        app_form = QFormLayout(app_tab)
        app_form.setSpacing(12)
        app_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["dark", "light"])
        app_form.addRow("Theme:", self.theme_combo)

        tabs.addTab(app_tab, "Appearance")

        # ---- Tab: Network --------------------------------------------
        net_tab = QWidget()
        net_form = QFormLayout(net_tab)
        net_form.setSpacing(12)
        net_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.speed_limit_spin = QSpinBox()
        self.speed_limit_spin.setRange(0, 100_000)
        self.speed_limit_spin.setSuffix(" KB/s")
        self.speed_limit_spin.setSpecialValueText("Unlimited")
        net_form.addRow("Speed limit:", self.speed_limit_spin)

        self.segments_net_spin = QSpinBox()
        self.segments_net_spin.setRange(1, 16)
        net_form.addRow("Max segments per download:", self.segments_net_spin)

        tabs.addTab(net_tab, "Network")

        # ---- Buttons -------------------------------------------------
        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.button(QDialogButtonBox.StandardButton.Save).setObjectName("primaryBtn")
        btn_box.accepted.connect(self._save_settings)
        btn_box.rejected.connect(self.reject)
        root.addWidget(btn_box)

    # ------------------------------------------------------------------
    # Load / Save
    # ------------------------------------------------------------------

    def _load_settings(self) -> None:
        s = self.db.get_all_settings()
        self.save_path_edit.setText(s.get("save_path", os.path.expanduser("~/Downloads")))
        self.max_concurrent_spin.setValue(int(s.get("max_concurrent", "3")))
        idx = self.segments_combo.findData(int(s.get("segments", "8")))
        if idx >= 0:
            self.segments_combo.setCurrentIndex(idx)
        theme_idx = self.theme_combo.findText(s.get("theme", "dark"))
        if theme_idx >= 0:
            self.theme_combo.setCurrentIndex(theme_idx)
        self.speed_limit_spin.setValue(int(s.get("speed_limit", "0")))
        self.auto_cat_cb.setChecked(s.get("auto_categorize", "1") == "1")
        self.ask_now_later_cb.setChecked(s.get("ask_now_later", "1") == "1")
        if hasattr(self, "segments_net_spin"):
            self.segments_net_spin.setValue(int(s.get("segments", "8")))

    def _save_settings(self) -> None:
        path = self.save_path_edit.text().strip()
        if not path:
            path = os.path.expanduser("~/Downloads")
            self.save_path_edit.setText(path)
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Invalid folder", f"Cannot use folder:\n{path}")
            return
        segs = self.segments_combo.currentData()
        if segs is None and hasattr(self, "segments_net_spin"):
            segs = self.segments_net_spin.value()
        if segs is None:
            segs = 8
        if hasattr(self, "segments_net_spin"):
            self.segments_net_spin.setValue(int(segs))

        self.db.set_setting("save_path", path)
        self.db.set_setting("max_concurrent", str(self.max_concurrent_spin.value()))
        self.db.set_setting("segments", str(segs))
        self.db.set_setting("theme", self.theme_combo.currentText())
        self.db.set_setting("speed_limit", str(self.speed_limit_spin.value()))
        self.db.set_setting("auto_categorize", "1" if self.auto_cat_cb.isChecked() else "0")
        self.db.set_setting("ask_now_later", "1" if self.ask_now_later_cb.isChecked() else "0")
        self.accept()

    # ------------------------------------------------------------------
    # Browse
    # ------------------------------------------------------------------

    def _browse_save_path(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Select Default Save Folder", self.save_path_edit.text()
        )
        if path:
            self.save_path_edit.setText(path)
