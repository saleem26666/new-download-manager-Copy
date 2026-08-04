"""Speed Limiter dialog – matches IDM's Downloads → Speed Limiter."""

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QSlider, QSpinBox, QCheckBox, QPushButton,
    QDialogButtonBox, QFrame,
)
from PyQt6.QtCore import Qt

from core.database import Database


class SpeedLimiterDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Speed Limiter")
        self.setFixedWidth(400)
        self.setModal(True)
        self._build_ui()
        self._load()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(16)
        root.setContentsMargins(20, 20, 20, 20)

        title = QLabel("Download Speed Limit")
        title.setObjectName("dialogTitle")
        root.addWidget(title)

        div = QFrame(); div.setFrameShape(QFrame.Shape.HLine); div.setObjectName("divider")
        root.addWidget(div)

        self.enable_cb = QCheckBox("Enable speed limit")
        self.enable_cb.toggled.connect(self._on_toggle)
        root.addWidget(self.enable_cb)

        # Slider + spinbox row
        hl = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 10240)   # 0–10 240 KB/s
        self.slider.setTickInterval(512)
        self.slider.valueChanged.connect(self._on_slider)
        hl.addWidget(self.slider)

        self.spin = QSpinBox()
        self.spin.setRange(0, 10240)
        self.spin.setSuffix(" KB/s")
        self.spin.setSpecialValueText("Unlimited")
        self.spin.setFixedWidth(110)
        self.spin.valueChanged.connect(self._on_spin)
        hl.addWidget(self.spin)
        root.addLayout(hl)

        note = QLabel("0 KB/s = Unlimited.  Applies to new downloads.")
        note.setStyleSheet("color: #6b7280; font-size: 12px;")
        root.addWidget(note)

        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primaryBtn")
        btn_box.accepted.connect(self._save)
        btn_box.rejected.connect(self.reject)
        root.addWidget(btn_box)

    def _load(self) -> None:
        val = int(self.db.get_setting("speed_limit", "0"))
        self.spin.blockSignals(True)
        self.slider.blockSignals(True)
        self.spin.setValue(val)
        self.slider.setValue(val)
        self.spin.blockSignals(False)
        self.slider.blockSignals(False)
        self.enable_cb.setChecked(val > 0)
        self._on_toggle(val > 0)

    def _on_toggle(self, enabled: bool) -> None:
        self.slider.setEnabled(enabled)
        self.spin.setEnabled(enabled)

    def _on_slider(self, v: int) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(v)
        self.spin.blockSignals(False)

    def _on_spin(self, v: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(v)
        self.slider.blockSignals(False)

    def _save(self) -> None:
        val = self.spin.value() if self.enable_cb.isChecked() else 0
        self.db.set_setting("speed_limit", str(val))
        self.accept()
