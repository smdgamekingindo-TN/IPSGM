"""PySide6 dashboard for the incremental IPSGM desktop migration.

The legacy Tkinter entry point remains untouched until every operational screen
has a Qt replacement. This dashboard reuses the existing service and SQLite
contracts; it does not introduce a second schema or business-rule implementation.
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService


class _WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _DashboardLoadWorker(QRunnable):
    def __init__(self, search: str) -> None:
        super().__init__()
        self.search = search
        self.signals = _WorkerSignals()

    def run(self) -> None:
        try:
            colleges = CollegeService().list_colleges(self.search)
            with get_connection() as connection:
                rooms = connection.execute(
                    """SELECT DISTINCT a.participant_college_id, r.room_number
                       FROM room_allocations a
                       JOIN accommodation_rooms r ON r.id=a.room_id
                       WHERE r.is_active=1
                       ORDER BY a.participant_college_id, r.room_number"""
                ).fetchall()
                strength = connection.execute(
                    """SELECT c.id,
                              (SELECT COUNT(*) FROM students s
                               WHERE s.college_id=c.id AND s.is_active=1) AS students,
                              (SELECT COUNT(*) FROM staff_members f
                               WHERE f.college_id=c.id AND f.is_active=1) AS staff
                       FROM colleges c WHERE c.is_active=1"""
                ).fetchall()
                students = connection.execute(
                    "SELECT COUNT(*) FROM students WHERE is_active=1"
                ).fetchone()[0]
                staff = connection.execute(
                    "SELECT COUNT(*) FROM staff_members WHERE is_active=1"
                ).fetchone()[0]
                chest_numbers = connection.execute(
                    """SELECT COUNT(*) FROM event_chest_numbers
                       WHERE chest_number IS NOT NULL AND TRIM(chest_number) != ''"""
                ).fetchone()[0]

            room_names: dict[int, list[str]] = {}
            for item in rooms:
                college_id = int(item["participant_college_id"])
                room = str(item["room_number"])
                if room not in room_names.setdefault(college_id, []):
                    room_names[college_id].append(room)
            counts = {
                int(row["id"]): (int(row["students"]), int(row["staff"]))
                for row in strength
            }
            payload = {
                "colleges": colleges,
                "counts": counts,
                "rooms": {key: ", ".join(value) for key, value in room_names.items()},
                "totals": (len(colleges), int(students), int(staff), int(chest_numbers)),
            }
            self.signals.finished.emit(payload)
        except Exception as exc:
            self.signals.failed.emit(str(exc))


class IPSGMQtApplication(QMainWindow):
    """Responsive Qt dashboard; operational screens are migrated incrementally."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("IPSGM Management")
        self.resize(1360, 860)
        self.setMinimumSize(900, 620)
        self.colleges = CollegeService()
        self.selected_college_id: int | None = None
        self.thread_pool = QThreadPool.globalInstance()
        self._load_worker: _DashboardLoadWorker | None = None
        self._build_ui()
        self.refresh_dashboard()

    def _build_ui(self) -> None:
        root = QWidget(self)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(190)
        sidebar.setMaximumWidth(225)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(18, 24, 18, 18)
        brand = QLabel("IPSGM")
        brand.setObjectName("brand")
        side_layout.addWidget(brand)
        side_layout.addWidget(QLabel("MEET MANAGEMENT · 2026–27"))
        side_layout.addSpacing(18)
        for label in (
            "Import Data", "Student Management", "Chest Number Allocator",
            "Staff Management", "Money Calculator", "Room Allocation",
            "Points Entry", "Database Backup & Restore",
        ):
            button = QPushButton(label)
            button.setObjectName("navButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip("This workflow is being migrated from the legacy desktop UI.")
            button.setEnabled(False)
            side_layout.addWidget(button)
        side_layout.addStretch(1)
        offline = QLabel("OFFLINE DESKTOP\nSQLite · Local data")
        offline.setObjectName("sidebarFoot")
        side_layout.addWidget(offline)

        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(26, 22, 26, 22)
        main_layout.setSpacing(16)

        top = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("Meet Control Centre")
        title.setObjectName("pageTitle")
        subtitle = QLabel("29th Inter Polytechnic Sports & Games Meet")
        subtitle.setObjectName("muted")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        top.addLayout(titles)
        top.addStretch(1)
        refresh_button = QPushButton("Refresh")
        refresh_button.clicked.connect(self.refresh_dashboard)
        top.addWidget(refresh_button)
        main_layout.addLayout(top)

        self.stat_labels: list[QLabel] = []
        stats = QHBoxLayout()
        stats.setSpacing(12)
        for caption in ("COLLEGES", "STUDENTS", "STAFF", "SPORTS CHEST NUMBERS"):
            card = QFrame()
            card.setObjectName("statCard")
            card_layout = QVBoxLayout(card)
            label = QLabel(caption)
            label.setObjectName("muted")
            number = QLabel("—")
            number.setObjectName("statNumber")
            card_layout.addWidget(label)
            card_layout.addWidget(number)
            stats.addWidget(card, 1)
            self.stat_labels.append(number)
        main_layout.addLayout(stats)

        workspace = QHBoxLayout()
        workspace.setSpacing(14)
        table_panel = QFrame()
        table_panel.setObjectName("panel")
        table_layout = QVBoxLayout(table_panel)
        table_header = QHBoxLayout()
        heading = QLabel("Participating Colleges")
        heading.setObjectName("sectionTitle")
        table_header.addWidget(heading)
        table_header.addStretch(1)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by college code or name…")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMaximumWidth(320)
        self.search_input.textChanged.connect(self._schedule_refresh)
        table_header.addWidget(self.search_input)
        table_layout.addLayout(table_header)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels([
            "Code", "College", "Students", "Staff", "Total People",
            "Allocated Room Numbers", "Coordinator", "Phone",
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.cellDoubleClicked.connect(self._show_participant_notice)
        table_layout.addWidget(self.table, 1)
        workspace.addWidget(table_panel, 1)

        editor_panel = QFrame()
        editor_panel.setObjectName("panel")
        editor_panel.setMinimumWidth(270)
        editor_panel.setMaximumWidth(330)
        editor_layout = QVBoxLayout(editor_panel)
        editor_title = QLabel("College Details")
        editor_title.setObjectName("sectionTitle")
        editor_layout.addWidget(editor_title)
        editor_layout.addWidget(QLabel("Use the details supplied by the institution."))
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.fields: dict[str, QLineEdit] = {}
        for key, label in (
            ("college_code", "College code"),
            ("name", "College name"),
            ("student_strength", "Total student strength"),
            ("contact_person", "Coordinator / contact person"),
            ("contact_phone", "Contact phone"),
        ):
            entry = QLineEdit()
            entry.setClearButtonEnabled(True)
            self.fields[key] = entry
            form.addRow(label, entry)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(form_widget)
        editor_layout.addWidget(scroll, 1)

        save = QPushButton("Save College")
        save.setObjectName("primaryButton")
        save.clicked.connect(self.save_college)
        clear = QPushButton("Clear Form")
        clear.clicked.connect(self.clear_form)
        delete = QPushButton("Delete College")
        delete.setObjectName("dangerButton")
        delete.clicked.connect(self.delete_selected_college)
        editor_layout.addWidget(save)
        editor_layout.addWidget(clear)
        editor_layout.addWidget(delete)
        note = QLabel("Select a college to edit. Permanent deletion also removes linked operational data.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        editor_layout.addWidget(note)
        workspace.addWidget(editor_panel)
        main_layout.addLayout(workspace, 1)

        shell.addWidget(sidebar)
        shell.addWidget(main, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage("Ready")

        self.setStyleSheet("""
            QMainWindow, QWidget { background: #f3f5f9; color: #17243a; font-size: 13px; }
            QFrame#sidebar { background: #17243a; color: #e8eef7; }
            QLabel#brand { color: white; font-size: 28px; font-weight: 800; }
            QLabel#sidebarFoot { color: #aab7ca; }
            QPushButton#navButton { text-align: left; color: #dce5f2; background: transparent;
                border: 0; padding: 10px 8px; }
            QPushButton#navButton:disabled { color: #aab7ca; }
            QLabel#pageTitle { font-size: 25px; font-weight: 750; }
            QLabel#sectionTitle { font-size: 17px; font-weight: 700; }
            QLabel#muted { color: #68778d; }
            QFrame#statCard, QFrame#panel { background: white; border: 1px solid #e1e7ef;
                border-radius: 10px; }
            QLabel#statNumber { font-size: 25px; font-weight: 750; color: #17243a; }
            QLineEdit { background: white; border: 1px solid #cbd5e1; border-radius: 6px;
                padding: 8px; min-height: 20px; }
            QTableWidget { background: white; alternate-background-color: #f7f9fc;
                border: 1px solid #e1e7ef; gridline-color: #edf0f5; }
            QHeaderView::section { background: #e9eef5; padding: 8px; border: 0;
                font-weight: 650; }
            QPushButton { background: #e8edf5; border: 0; border-radius: 6px;
                padding: 9px 13px; font-weight: 600; }
            QPushButton:hover { background: #dce5f1; }
            QPushButton#primaryButton { background: #245db5; color: white; }
            QPushButton#primaryButton:hover { background: #1d4f9c; }
            QPushButton#dangerButton { background: #8f1d2c; color: white; }
            QPushButton#dangerButton:hover { background: #6f1521; }
        """)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(250)
        self._refresh_timer.timeout.connect(self.refresh_dashboard)

    def _schedule_refresh(self, _text: str) -> None:
        self._refresh_timer.start()

    def refresh_dashboard(self) -> None:
        worker = _DashboardLoadWorker(self.search_input.text().strip())
        worker.signals.finished.connect(self._apply_dashboard_data)
        worker.signals.failed.connect(self._show_load_error)
        self._load_worker = worker
        self.statusBar().showMessage("Loading dashboard…")
        self.thread_pool.start(worker)

    def _apply_dashboard_data(self, data: dict[str, Any]) -> None:
        colleges = data["colleges"]
        counts = data["counts"]
        rooms = data["rooms"]
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(colleges))
        for row_index, college in enumerate(colleges):
            college_id = int(college["id"])
            student_count, staff_count = counts.get(college_id, (0, 0))
            values = (
                college["college_code"], college["name"], student_count, staff_count,
                student_count + staff_count, rooms.get(college_id, "Not allocated"),
                college.get("contact_person") or "", college.get("contact_phone") or "",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column in (2, 3, 4):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, college_id)
                self.table.setItem(row_index, column, item)
        self.table.setUpdatesEnabled(True)
        for label, value in zip(self.stat_labels, data["totals"]):
            label.setText(f"{value:,}")
        self.statusBar().showMessage(f"Loaded {len(colleges)} participating colleges", 4000)

    def _show_load_error(self, message: str) -> None:
        self.statusBar().showMessage("Could not load dashboard data")
        QMessageBox.critical(self, "Database error", f"Could not load dashboard data.\n\n{message}")

    def _selected_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _on_selection_changed(self) -> None:
        college_id = self._selected_id()
        if college_id is None:
            return
        college = self.colleges.get_college(college_id)
        if college:
            self.selected_college_id = college_id
            for key, field in self.fields.items():
                field.setText(str(college.get(key) or ""))

    def _form_data(self) -> dict[str, str]:
        return {key: field.text().strip() for key, field in self.fields.items()}

    def clear_form(self) -> None:
        self.selected_college_id = None
        self.table.clearSelection()
        for field in self.fields.values():
            field.clear()

    def save_college(self) -> None:
        try:
            data = self._form_data()
            if self.selected_college_id is None:
                self.colleges.create_college(data)
                message = "College created successfully."
            else:
                self.colleges.update_college(self.selected_college_id, data)
                message = "College updated successfully."
            self.clear_form()
            self.refresh_dashboard()
            QMessageBox.information(self, "IPSGM", message)
        except ValueError as exc:
            QMessageBox.warning(self, "Validation error", str(exc))
        except Exception as exc:
            QMessageBox.critical(self, "Database error", f"Could not save the college.\n\n{exc}")

    def delete_selected_college(self) -> None:
        college_id = self._selected_id() or self.selected_college_id
        if college_id is None:
            QMessageBox.warning(self, "Select a college", "Select a college from the table first.")
            return
        college = self.colleges.get_college(college_id)
        if not college:
            QMessageBox.warning(self, "College not found", "Refresh the list and try again.")
            return
        label = f'{college["college_code"]} · {college["name"]}'
        first = QMessageBox.warning(
            self, "Permanently delete college",
            f"Delete {label} and ALL data linked to it?\n\n"
            "This includes students, staff, approvals, event entries, chest numbers, "
            "payments, room allocations, results and import records. This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if first != QMessageBox.StandardButton.Yes:
            return
        second = QMessageBox.question(
            self, "Final confirmation", f"Confirm permanent deletion of {label}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if second != QMessageBox.StandardButton.Yes:
            return
        try:
            self.colleges.delete_college(college_id)
            self.clear_form()
            self.refresh_dashboard()
            QMessageBox.information(self, "College deleted", f"{label} and its linked data were deleted.")
        except Exception as exc:
            QMessageBox.critical(self, "College deletion failed", str(exc))

    def _show_participant_notice(self, _row: int, _column: int) -> None:
        QMessageBox.information(
            self, "College participants",
            "The college dashboard is now on Qt. The participant detail window is still being migrated; "
            "the existing Tkinter workflow remains available through the legacy entry point.",
        )


def create_application() -> QApplication:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("IPSGM Management")
    app.setOrganizationName("IPSGM")
    return app
