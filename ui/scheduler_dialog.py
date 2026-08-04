"""
SchedulerDialog – IDM-style Downloads → Scheduler.

Left: queue names
Right tabs conceptually:
  • Schedule — start/stop times, startup
  • Files in the queue — max simultaneous + queued file list
"""

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QRadioButton, QCheckBox, QTimeEdit,
    QSpinBox, QGroupBox, QFrame, QTabWidget,
    QListWidget, QListWidgetItem, QSplitter, QWidget,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
)
from PyQt6.QtCore import Qt, QTime

from core.database import Database
from ui.download_table import fmt_size


class SchedulerDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.result_action = ""  # "start" | "stop" | ""
        self.setWindowTitle("Scheduler")
        self.setMinimumSize(720, 520)
        self.setModal(True)
        self._build_ui()
        self._load()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        # ── Left ───────────────────────────────────────────────────────
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 10, 0, 10)
        ll.setSpacing(6)
        queue_lbl = QLabel("Queues")
        queue_lbl.setObjectName("sidebarHeader")
        ll.addWidget(queue_lbl)

        self.queue_list = QListWidget()
        self.queue_list.addItem(QListWidgetItem("Main download queue"))
        self.queue_list.setCurrentRow(0)
        ll.addWidget(self.queue_list)
        splitter.addWidget(left)

        # ── Right: title + tabs ────────────────────────────────────────
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(10, 10, 10, 10)
        rl.setSpacing(8)

        self.page_title = QLabel("Main download queue")
        self.page_title.setObjectName("dialogTitle")
        rl.addWidget(self.page_title)

        self.tabs = QTabWidget()
        rl.addWidget(self.tabs)

        # ── Tab: Schedule ──────────────────────────────────────────────
        sched_page = QWidget()
        sp = QVBoxLayout(sched_page)
        sp.setSpacing(10)

        type_group = QGroupBox("Download type")
        tl = QVBoxLayout(type_group)
        self.rb_onetime = QRadioButton("One-time downloading")
        self.rb_onetime.setChecked(True)
        tl.addWidget(self.rb_onetime)
        sp.addWidget(type_group)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.cb_startup = QCheckBox("Start download queue on app startup")
        form.addRow("", self.cb_startup)

        self.cb_start_at = QCheckBox("Start download at:")
        self.start_time = QTimeEdit(QTime(11, 0))
        self.start_time.setDisplayFormat("HH:mm")
        self.start_time.setEnabled(False)
        self.cb_start_at.toggled.connect(self.start_time.setEnabled)
        start_row = QHBoxLayout()
        start_row.addWidget(self.cb_start_at)
        start_row.addWidget(self.start_time)
        start_row.addStretch()
        form.addRow("", start_row)

        self.cb_stop_at = QCheckBox("Stop download at:")
        self.stop_time = QTimeEdit(QTime(7, 30))
        self.stop_time.setDisplayFormat("HH:mm")
        self.stop_time.setEnabled(False)
        self.cb_stop_at.toggled.connect(self.stop_time.setEnabled)
        stop_row = QHBoxLayout()
        stop_row.addWidget(self.cb_stop_at)
        stop_row.addWidget(self.stop_time)
        stop_row.addStretch()
        form.addRow("", stop_row)

        self.retry_spin = QSpinBox()
        self.retry_spin.setRange(1, 50)
        form.addRow("Retries on failure:", self.retry_spin)
        sp.addLayout(form)

        post = QGroupBox("When done")
        pl = QVBoxLayout(post)
        self.cb_exit_app = QCheckBox("Exit application when queue finishes")
        self.cb_shutdown = QCheckBox("Turn off computer when done (Windows)")
        pl.addWidget(self.cb_exit_app)
        pl.addWidget(self.cb_shutdown)
        sp.addWidget(post)
        sp.addStretch()
        self.tabs.addTab(sched_page, "Schedule")

        # ── Tab: Files in the queue (IDM-style) ────────────────────────
        files_page = QWidget()
        fp = QVBoxLayout(files_page)
        fp.setSpacing(10)

        lim_row = QHBoxLayout()
        lim_row.addWidget(QLabel("Download"))
        self.max_concurrent_spin = QSpinBox()
        self.max_concurrent_spin.setRange(1, 10)
        self.max_concurrent_spin.setFixedWidth(60)
        lim_row.addWidget(self.max_concurrent_spin)
        lim_row.addWidget(QLabel("files at the same time"))
        lim_row.addStretch()
        fp.addLayout(lim_row)

        note = QLabel(
            "Queued files wait here. Use Start now / toolbar Start Queue to begin. "
            "Only this many run together."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        fp.addWidget(note)

        self.queue_table = QTableWidget(0, 4)
        self.queue_table.setHorizontalHeaderLabels(
            ["File name", "Size", "Status", "Save path"]
        )
        self.queue_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.queue_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.queue_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.queue_table.verticalHeader().setVisible(False)
        fp.addWidget(self.queue_table)

        self.tabs.addTab(files_page, "Files in the queue")
        # Open on Files tab by default — matches what users expect for concurrent limit
        self.tabs.setCurrentIndex(1)

        splitter.addWidget(right)
        splitter.setSizes([160, 560])

        # ── Bottom buttons ─────────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(10, 6, 10, 10)
        btn_row.addStretch()

        start_now = QPushButton("▶  Start now")
        start_now.setObjectName("primaryBtn")
        start_now.clicked.connect(self._start_now)
        stop_btn = QPushButton("⏹  Stop")
        stop_btn.clicked.connect(self._stop_now)
        apply_btn = QPushButton("Apply")
        apply_btn.clicked.connect(self._apply)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)

        for b in (start_now, stop_btn, apply_btn, close_btn):
            btn_row.addWidget(b)
        root.addLayout(btn_row)

    def _refresh_queue_table(self) -> None:
        rows = (
            self.db.get_downloads_by_status("queued")
            + self.db.get_downloads_by_status("paused")
            + self.db.get_downloads_by_status("stopped")
        )
        self.queue_table.setRowCount(0)
        for r in rows:
            row = self.queue_table.rowCount()
            self.queue_table.insertRow(row)
            self.queue_table.setItem(row, 0, QTableWidgetItem(r.get("filename", "")))
            self.queue_table.setItem(row, 1, QTableWidgetItem(fmt_size(r.get("total_size", 0))))
            self.queue_table.setItem(row, 2, QTableWidgetItem(r.get("status", "")))
            self.queue_table.setItem(row, 3, QTableWidgetItem(r.get("save_path", "")))

    def _load(self) -> None:
        self.cb_startup.setChecked(self.db.get_setting("sched_startup", "0") == "1")
        self.cb_shutdown.setChecked(self.db.get_setting("sched_shutdown", "0") == "1")
        self.cb_exit_app.setChecked(self.db.get_setting("sched_exit_app", "0") == "1")
        self.retry_spin.setValue(int(self.db.get_setting("sched_retries", "10")))

        self.cb_start_at.setChecked(self.db.get_setting("sched_start_enabled", "0") == "1")
        self.cb_stop_at.setChecked(self.db.get_setting("sched_stop_enabled", "0") == "1")
        st = QTime.fromString(self.db.get_setting("sched_start_time", "11:00"), "HH:mm")
        if st.isValid():
            self.start_time.setTime(st)
        et = QTime.fromString(self.db.get_setting("sched_stop_time", "07:30"), "HH:mm")
        if et.isValid():
            self.stop_time.setTime(et)

        self.max_concurrent_spin.setValue(int(self.db.get_setting("max_concurrent", "3")))
        self._refresh_queue_table()

    def _save(self) -> None:
        self.db.set_setting("sched_startup", "1" if self.cb_startup.isChecked() else "0")
        self.db.set_setting("sched_shutdown", "1" if self.cb_shutdown.isChecked() else "0")
        self.db.set_setting("sched_exit_app", "1" if self.cb_exit_app.isChecked() else "0")
        self.db.set_setting("sched_retries", str(self.retry_spin.value()))
        self.db.set_setting("sched_start_enabled", "1" if self.cb_start_at.isChecked() else "0")
        self.db.set_setting("sched_stop_enabled", "1" if self.cb_stop_at.isChecked() else "0")
        self.db.set_setting("sched_start_time", self.start_time.time().toString("HH:mm"))
        self.db.set_setting("sched_stop_time", self.stop_time.time().toString("HH:mm"))
        self.db.set_setting("max_concurrent", str(self.max_concurrent_spin.value()))

    def _apply(self) -> None:
        self._save()
        self.result_action = ""
        self.accept()

    def _start_now(self) -> None:
        self._save()
        self.result_action = "start"
        self.accept()

    def _stop_now(self) -> None:
        self._save()
        self.result_action = "stop"
        self.accept()
