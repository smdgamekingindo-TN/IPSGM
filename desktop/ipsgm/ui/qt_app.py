"""PySide6 dashboard for the incremental IPSGM desktop migration.

The legacy Tkinter entry point remains untouched until every operational screen
has a Qt replacement. This dashboard reuses the existing service and SQLite
contracts; it does not introduce a second schema or business-rule implementation.
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QColor
from openpyxl import Workbook
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.student_service import StudentService
from ipsgm.repositories.student_repository import StudentRepository
from ipsgm.services.staff_service import StaffService
from ipsgm.services.participant_assignment_service import ParticipantAssignmentService
from ipsgm.ui.qt_import_dialog import QtImportDialog
from ipsgm.ui.qt_money_dialog import QtMoneyCalculatorDialog
from ipsgm.ui.qt_room_dialog import QtRoomAllocationDialog
from ipsgm.ui.qt_points_dialog import QtPointsEntryDialog
from ipsgm.ui.qt_database_backup_dialog import QtDatabaseBackupDialog
from ipsgm.ui.qt_payment_dialog import QtPaymentManagementDialog
from ipsgm.ui.qt_event_preferences_dialog import QtEventPreferenceReviewDialog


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
                    """SELECT COUNT(*) FROM students
                       WHERE is_active=1 AND chest_number IS NOT NULL
                         AND TRIM(CAST(chest_number AS TEXT)) != ''"""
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
        self.student_management_dialogs = []
        self.staff_management_dialogs = []
        self.import_dialogs = []
        self.chest_allocator_dialogs = []
        self.money_calculator_dialogs = []
        self.room_allocation_dialogs = []
        self.points_entry_dialogs = []
        self.database_backup_dialogs = []
        self.payment_management_dialogs = []
        self.event_preference_dialogs = []
        for label in (
            "Import Data", "Student Management", "Chest Number Allocator",
            "Staff Management", "Money Calculator", "Room Allocation",
            "Points Entry", "Fee Collection & Receipts", "Imported Event Choices", "Database Backup & Restore", "Clear All Data",
        ):
            button = QPushButton(label)
            button.setObjectName("navButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(
                "Import and validate Excel workbooks using editable column mapping." if label == "Import Data"
                else "Open the migrated Qt student workflow." if label == "Student Management"
                else "Open the migrated Qt staff workflow." if label == "Staff Management"
                else "Allocate unique random chest numbers to approved, paid athletics participants." if label == "Chest Number Allocator"
                else "This workflow is being migrated from the legacy desktop UI."
            )
            button.setEnabled(label in {"Import Data", "Student Management", "Staff Management", "Chest Number Allocator", "Money Calculator", "Room Allocation", "Points Entry", "Fee Collection & Receipts", "Imported Event Choices", "Database Backup & Restore", "Clear All Data"})
            if label == "Import Data":
                button.clicked.connect(self.open_import_center)
            elif label == "Student Management":
                button.clicked.connect(self.open_student_management)
            elif label == "Staff Management":
                button.clicked.connect(self.open_staff_management)
            elif label == "Chest Number Allocator":
                button.clicked.connect(self.open_chest_allocator)
            elif label == "Money Calculator":
                button.clicked.connect(self.open_money_calculator)
            elif label == "Room Allocation":
                button.clicked.connect(self.open_room_allocation)
            elif label == "Points Entry":
                button.clicked.connect(self.open_points_entry)
            elif label == "Fee Collection & Receipts":
                button.clicked.connect(self.open_payment_management)
            elif label == "Imported Event Choices":
                button.clicked.connect(self.open_event_preferences)
            elif label == "Database Backup & Restore":
                button.clicked.connect(self.open_database_backup)
            elif label == "Clear All Data":
                button.clicked.connect(self.clear_all_data)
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

    def open_import_center(self) -> None:
        dialog = QtImportDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.import_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: (
                self.import_dialogs.remove(d) if d in self.import_dialogs else None,
                self.refresh_dashboard(),
            )
        )

    def open_chest_allocator(self) -> None:
        dialog = ChestNumberAllocatorDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.chest_allocator_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: (
                self.chest_allocator_dialogs.remove(d) if d in self.chest_allocator_dialogs else None,
                self.refresh_dashboard(),
            )
        )

    def open_money_calculator(self) -> None:
        dialog = QtMoneyCalculatorDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.money_calculator_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self.money_calculator_dialogs.remove(d)
            if d in self.money_calculator_dialogs else None
        )

    def open_room_allocation(self) -> None:
        dialog = QtRoomAllocationDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.room_allocation_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self.room_allocation_dialogs.remove(d)
            if d in self.room_allocation_dialogs else None
        )

    def open_points_entry(self) -> None:
        dialog = QtPointsEntryDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.points_entry_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self.points_entry_dialogs.remove(d)
            if d in self.points_entry_dialogs else None
        )

    def clear_all_data(self) -> None:
        first = QMessageBox.warning(
            self, "Clear all application data",
            "This permanently deletes colleges, students, staff, event assignments, chest numbers, "
            "payments, rooms, and results. The official event catalogue and fee rules remain. "
            "Create a database backup first if you may need this data. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if first != QMessageBox.StandardButton.Yes:
            return
        second = QMessageBox.critical(
            self, "Confirm permanent deletion",
            "There is no undo. Delete ALL operational records now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if second != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                connection.execute("PRAGMA foreign_keys=OFF")
                tables = [
                    row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' "
                        "AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                ]
                preserved = {
                    "schema_migrations", "competition_levels", "events",
                    "event_participation_limits", "college_category_limits", "fee_rules",
                }
                for table in tables:
                    if table not in preserved:
                        safe_name = table.replace('"', '""')
                        connection.execute(f'DELETE FROM "{safe_name}"')
                connection.execute("PRAGMA foreign_keys=ON")
            self.refresh_dashboard()
            QMessageBox.information(
                self, "Data cleared",
                "All operational data has been cleared. The event catalogue and fee rules were preserved.",
                parent=self,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Clear data failed", str(exc), parent=self)

    def open_payment_management(self) -> None:
        dialog = QtPaymentManagementDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.payment_management_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self.payment_management_dialogs.remove(d)
            if d in self.payment_management_dialogs else None
        )

    def open_event_preferences(self) -> None:
        dialog = QtEventPreferenceReviewDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.event_preference_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self.event_preference_dialogs.remove(d)
            if d in self.event_preference_dialogs else None
        )

    def open_database_backup(self) -> None:
        dialog = QtDatabaseBackupDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.database_backup_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self.database_backup_dialogs.remove(d)
            if d in self.database_backup_dialogs else None
        )

    def open_student_management(self) -> None:
        dialog = StudentManagementDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.student_management_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self.student_management_dialogs.remove(d)
            if d in self.student_management_dialogs else None
        )

    def open_staff_management(self) -> None:
        dialog = StaffManagementDialog(self)
        dialog.setModal(False)
        dialog.show()
        self.staff_management_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self.staff_management_dialogs.remove(d)
            if d in self.staff_management_dialogs else None
        )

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

    def _show_participant_notice(self, row: int, _column: int) -> None:
        item = self.table.item(row, 0)
        if item is None:
            return
        college_id = int(item.data(Qt.ItemDataRole.UserRole))
        college_name = self.table.item(row, 1).text() if self.table.item(row, 1) else "College"
        college_code = item.text()
        dialog = CollegeParticipantsDialog(self, college_id, f"{college_code} · {college_name}")
        dialog.setModal(False)
        dialog.show()
        self._participant_dialogs = getattr(self, "_participant_dialogs", [])
        self._participant_dialogs.append(dialog)
        dialog.finished.connect(lambda _result, d=dialog: self._participant_dialogs.remove(d)
                                if d in self._participant_dialogs else None)



class _ParticipantLoadWorker(QRunnable):
    def __init__(self, college_id: int) -> None:
        super().__init__()
        self.college_id = college_id
        self.signals = _WorkerSignals()

    def run(self) -> None:
        try:
            with get_connection() as connection:
                rooms = connection.execute(
                    """SELECT DISTINCT r.room_number
                       FROM room_allocations a
                       JOIN accommodation_rooms r ON r.id=a.room_id
                       WHERE a.participant_college_id=? AND r.is_active=1
                       ORDER BY r.room_number""",
                    (self.college_id,),
                ).fetchall()
                room_text = ", ".join(str(row["room_number"]) for row in rooms) or "Not allocated"
                students = connection.execute(
                    """SELECT pin_number AS person_code, participant_name AS full_name,
                              gender, date_of_birth, year_or_branch AS branch, mobile,
                              id, 'STUDENT' AS kind
                       FROM students WHERE college_id=? AND is_active=1""",
                    (self.college_id,),
                ).fetchall()
                staff = connection.execute(
                    """SELECT COALESCE(staff_code,'') AS person_code, full_name,
                              gender, date_of_birth, '' AS branch, mobile,
                              id, 'STAFF' AS kind
                       FROM staff_members
                       WHERE college_id=? AND is_active=1
                         AND staff_category='PARTICIPATING_FACULTY'""",
                    (self.college_id,),
                ).fetchall()
                fee_rows = connection.execute(
                    """SELECT charge_code, amount_paise FROM fee_rules
                       WHERE charge_code IN ('STUDENT_REGIONAL','STUDENT_STATE','FACULTY_EVENT')"""
                ).fetchall()
                fee_rates = {row["charge_code"]: int(row["amount_paise"]) for row in fee_rows}
                paid_rows = connection.execute(
                    """SELECT notes, level_code, COALESCE(SUM(amount_paise),0) AS paid_paise
                       FROM payment_records
                       WHERE college_id=? AND notes LIKE 'PERSON_PAYMENT|%'
                       GROUP BY notes, level_code""",
                    (self.college_id,),
                ).fetchall()
                paid_by_marker = {
                    (row["notes"], row["level_code"]): int(row["paid_paise"])
                    for row in paid_rows
                }
                staff_event_rows = connection.execute(
                    """SELECT a.staff_id, cl.code AS level_code, COUNT(*) AS event_count
                       FROM staff_event_assignments a
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       JOIN staff_members sm ON sm.id=a.staff_id
                       WHERE sm.college_id=? AND sm.is_active=1
                         AND sm.staff_category='PARTICIPATING_FACULTY'
                         AND cl.code IN ('REGIONAL','STATE')
                       GROUP BY a.staff_id, cl.code""",
                    (self.college_id,),
                ).fetchall()
                staff_event_counts = {
                    (int(row["staff_id"]), row["level_code"]): int(row["event_count"])
                    for row in staff_event_rows
                }

            data = []
            for person in list(students) + list(staff):
                statuses = {}
                person_id = int(person["id"])
                for level in ("REGIONAL", "STATE"):
                    if person["kind"] == "STUDENT":
                        charge = f"STUDENT_{level}"
                        marker = f"PERSON_PAYMENT|STUDENT|{person_id}|{level}"
                        fee = fee_rates.get(charge, 0)
                        paid = paid_by_marker.get((marker, level), 0)
                        statuses[level] = "Paid" if fee > 0 and paid >= fee else "Unpaid"
                    else:
                        marker = f"PERSON_PAYMENT|STAFF|{person_id}|{level}"
                        if staff_event_counts.get((person_id, level), 0) == 0:
                            statuses[level] = "No Event"
                        else:
                            fee = fee_rates.get("FACULTY_EVENT", 0)
                            paid = paid_by_marker.get((marker, level), 0)
                            statuses[level] = "Paid" if fee > 0 and paid >= fee else "Unpaid"
                data.append((
                    person["person_code"] or "—",
                    person["full_name"],
                    person["gender"] or "—",
                    person["date_of_birth"] or "—",
                    person["branch"] or "—",
                    person["mobile"] or "—",
                    room_text,
                    statuses["REGIONAL"],
                    statuses["STATE"],
                ))
            self.signals.finished.emit(data)
        except Exception as exc:
            self.signals.failed.emit(str(exc))


class CollegeParticipantsDialog(QDialog):
    """Searchable combined student and participating-faculty roster."""

    HEADERS = (
        "PIN / CFMS ID", "Name", "Gender", "Date of Birth", "Year / Branch",
        "Mobile", "Room Numbers", "Regional Payment", "State Payment",
    )

    def __init__(self, parent: QWidget, college_id: int, college_label: str) -> None:
        super().__init__(parent)
        self.college_id = college_id
        self.college_label = college_label
        self.all_rows: list[tuple[str, ...]] = []
        self.thread_pool = QThreadPool.globalInstance()
        self.setWindowTitle(f"Participants · {college_label}")
        self.resize(1420, 820)
        self.setMinimumSize(900, 580)

        layout = QVBoxLayout(self)
        heading = QLabel(college_label)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search ID, name, gender, DOB, branch, mobile, room or payment…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        toolbar.addWidget(self.search, 1)
        self.export_button = QPushButton("Export Excel")
        self.export_button.clicked.connect(self.export_excel)
        toolbar.addWidget(self.export_button)
        self.count_label = QLabel("Loading participants…")
        toolbar.addWidget(self.count_label)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        self.status_label = QLabel("Loading data from the existing IPSGM database…")
        layout.addWidget(self.status_label)

        worker = _ParticipantLoadWorker(college_id)
        worker.signals.finished.connect(self._on_loaded)
        worker.signals.failed.connect(self._on_failed)
        self._worker = worker
        self.thread_pool.start(worker)

    def _on_loaded(self, rows: list[tuple[str, ...]]) -> None:
        self.all_rows = rows
        self._apply_filter()
        self.status_label.setText("Participant data loaded.")

    def _on_failed(self, message: str) -> None:
        self.status_label.setText("Could not load participant data.")
        QMessageBox.critical(self, "Participant list failed", message)

    def _apply_filter(self, _query: str = "") -> None:
        query = self.search.text().strip().casefold()
        visible = [
            row for row in self.all_rows
            if not query or query in " ".join(str(value) for value in row).casefold()
        ]
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(visible))
        for row_index, values in enumerate(visible):
            for column, value in enumerate(values):
                self.table.setItem(row_index, column, QTableWidgetItem(str(value)))
        self.table.setUpdatesEnabled(True)
        self.count_label.setText(f"{len(visible)} shown · {len(self.all_rows)} total")

    def export_excel(self) -> None:
        if not self.table.rowCount():
            QMessageBox.information(self, "Nothing to export", "There are no visible participant rows.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export college participants", "college-participants.xlsx",
            "Excel workbook (*.xlsx)",
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            from openpyxl import Workbook
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Participants"
            sheet.append(list(self.HEADERS))
            for row_index in range(self.table.rowCount()):
                sheet.append([
                    self.table.item(row_index, column).text()
                    if self.table.item(row_index, column) else ""
                    for column in range(self.table.columnCount())
                ])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for cells in sheet.columns:
                letter = cells[0].column_letter
                width = max((len(str(cell.value or "")) for cell in cells), default=10)
                sheet.column_dimensions[letter].width = min(36, max(12, width + 2))
            workbook.save(path)
            QMessageBox.information(
                self, "Export complete",
                f"Exported {self.table.rowCount()} visible participant rows.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Excel export failed", str(exc))




class StaffManagementDialog(QDialog):
    """Qt staff management using StaffService and existing staff-event assignments."""

    HEADERS = ("Staff Name", "College", "Gender", "Category", "Designation",
               "Mobile", "Games", "Approval")

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Staff Management · IPSGM")
        self.resize(1420, 820)
        self.setMinimumSize(980, 620)
        self.selected_staff_id: int | None = None
        colleges = CollegeService().list_colleges()
        self.college_ids = {f'{row["college_code"]} · {row["name"]}': int(row["id"])
                            for row in colleges}
        self._build()
        self.refresh_staff()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        heading = QLabel("Faculty & Staff Management")
        heading.setObjectName("sectionTitle")
        root.addWidget(heading)
        root.addWidget(QLabel("Manage participating faculty and officiating staff supplied by each college."))

        form = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Staff full name")
        self.code = QLineEdit()
        self.code.setPlaceholderText("Staff code / CFMS ID")
        self.designation = QLineEdit()
        self.designation.setPlaceholderText("Designation")
        self.mobile = QLineEdit()
        self.mobile.setPlaceholderText("Mobile")
        self.gender = QComboBox()
        self.gender.addItems(["Male", "Female", "Other"])
        self.category = QComboBox()
        self.category.addItems(["Participating Faculty", "Officiating"])
        self.college = QComboBox()
        self.college.addItems(list(self.college_ids))
        for widget in (self.name, self.code, self.designation, self.mobile,
                       self.gender, self.category, self.college):
            form.addWidget(widget, 1)
        root.addLayout(form)

        actions = QHBoxLayout()
        self.save_button = QPushButton("Add Staff")
        self.save_button.setObjectName("primaryButton")
        self.save_button.clicked.connect(self.save_staff)
        actions.addWidget(self.save_button)
        for label, handler in (
            ("Approve Selected", self.approve_selected),
            ("Reject Selected", self.reject_selected),
            ("Select All", self.select_all),
            ("Edit Games", self.edit_games),
            ("Delete Selected", self.delete_selected),
            ("Clear Form", self.clear_form),
        ):
            button = QPushButton(label)
            if label == "Delete Selected":
                button.setObjectName("dangerButton")
            button.clicked.connect(handler)
            actions.addWidget(button)
        root.addLayout(actions)

        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search staff name, CFMS ID or mobile…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_staff)
        filters.addWidget(self.search, 2)
        self.college_filter = QComboBox()
        self.college_filter.addItem("All Colleges")
        self.college_filter.addItems(list(self.college_ids))
        self.college_filter.currentIndexChanged.connect(self.refresh_staff)
        filters.addWidget(self.college_filter, 2)
        self.count_label = QLabel("0 staff")
        filters.addWidget(self.count_label)
        root.addLayout(filters)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.cellClicked.connect(self._load_selected_form)
        root.addWidget(self.table, 1)

    def refresh_staff(self, *_args: Any) -> None:
        try:
            college_id = self.college_ids.get(self.college_filter.currentText())
            with get_connection() as connection:
                service = StaffService(connection)
                rows = service.list_staff(college_id=college_id, search=self.search.text().strip())
                assignments = connection.execute(
                    """SELECT DISTINCT a.staff_id, e.event_name
                       FROM staff_event_assignments a
                       JOIN staff_events e ON e.id=a.staff_event_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE e.is_active=1
                       ORDER BY e.event_name"""
                ).fetchall()
            game_labels: dict[int, list[str]] = {}
            for assignment in assignments:
                sid = int(assignment["staff_id"])
                label = str(assignment["event_name"])
                target = game_labels.setdefault(sid, [])
                if label not in target:
                    target.append(label)
            self.table.setUpdatesEnabled(False)
            self.table.setRowCount(len(rows))
            for row_index, row in enumerate(rows):
                sid = int(row["id"])
                status = str(row["approval_status"] or "PENDING").upper()
                category = str(row["staff_category"] or "").replace("_", " ").title()
                values = (
                    row["full_name"], f'{row["college_code"]} · {row["college_name"]}',
                    row["gender"] or "", category, row["designation"] or "",
                    row["mobile"] or "", ", ".join(game_labels.get(sid, [])) or "—", status,
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if column == 0:
                        item.setData(Qt.ItemDataRole.UserRole, sid)
                    if column == 7:
                        colors = {"APPROVED": ("#dcfce7", "#166534"),
                                  "PENDING": ("#fef3c7", "#92400e"),
                                  "REJECTED": ("#fee2e2", "#991b1b")}
                        bg, fg = colors.get(status, colors["PENDING"])
                        item.setBackground(QColor(bg))
                        item.setForeground(QColor(fg))
                    self.table.setItem(row_index, column, item)
            self.table.setUpdatesEnabled(True)
            self.count_label.setText(f"{len(rows)} staff")
        except Exception as exc:
            QMessageBox.critical(self, "Staff list failed", str(exc))

    def _selected_ids(self) -> list[int]:
        ids = []
        for index in self.table.selectionModel().selectedRows():
            item = self.table.item(index.row(), 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) is not None:
                ids.append(int(item.data(Qt.ItemDataRole.UserRole)))
        return list(dict.fromkeys(ids))

    def _load_selected_form(self, row_index: int, _column: int) -> None:
        item = self.table.item(row_index, 0)
        if item is None:
            return
        staff_id = int(item.data(Qt.ItemDataRole.UserRole))
        try:
            with get_connection() as connection:
                row = connection.execute(
                    "SELECT * FROM staff_members WHERE id=? AND is_active=1", (staff_id,)
                ).fetchone()
            if row is None:
                return
            self.selected_staff_id = staff_id
            self.name.setText(str(row["full_name"] or ""))
            self.code.setText(str(row["staff_code"] or ""))
            self.designation.setText(str(row["designation"] or ""))
            self.mobile.setText(str(row["mobile"] or ""))
            self.gender.setCurrentText(str(row["gender"] or "Male"))
            self.category.setCurrentText(
                "Participating Faculty" if row["staff_category"] == "PARTICIPATING_FACULTY"
                else "Officiating"
            )
            self.college.setCurrentText(next(
                (label for label, cid in self.college_ids.items() if cid == int(row["college_id"])), ""
            ))
            self.save_button.setText("Update Staff")
        except Exception as exc:
            QMessageBox.critical(self, "Staff load failed", str(exc))

    def save_staff(self) -> None:
        college_id = self.college_ids.get(self.college.currentText())
        if college_id is None:
            QMessageBox.warning(self, "Select college", "Choose a college before saving staff.")
            return
        category = ("PARTICIPATING_FACULTY" if self.category.currentText() == "Participating Faculty"
                    else "OFFICIATING")
        try:
            with get_connection() as connection:
                service = StaffService(connection)
                values = {
                    "college_id": college_id,
                    "full_name": self.name.text().strip(),
                    "staff_code": self.code.text().strip() or None,
                    "designation": self.designation.text().strip() or None,
                    "mobile": self.mobile.text().strip() or None,
                    "gender": self.gender.currentText(),
                    "staff_category": category,
                }
                if self.selected_staff_id is None:
                    service.create_staff(**values)
                    message = "Staff record created."
                else:
                    service.update_staff(self.selected_staff_id, **values)
                    message = "Staff record updated."
            self.clear_form()
            self.refresh_staff()
            QMessageBox.information(self, "Staff saved", message)
        except ValueError as exc:
            QMessageBox.warning(self, "Validation error", str(exc))
        except Exception as exc:
            QMessageBox.critical(self, "Staff save failed", str(exc))

    def clear_form(self) -> None:
        self.selected_staff_id = None
        for field in (self.name, self.code, self.designation, self.mobile):
            field.clear()
        self.gender.setCurrentIndex(0)
        self.category.setCurrentIndex(0)
        self.college.setCurrentIndex(0)
        self.save_button.setText("Add Staff")
        self.table.clearSelection()

    def select_all(self) -> None:
        self.table.selectAll()

    def approve_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            QMessageBox.warning(self, "Select staff", "Select one or more staff records first.")
            return
        with get_connection() as connection:
            pending = []
            for staff_id in ids:
                row = connection.execute(
                    "SELECT id FROM staff_members WHERE id=? AND is_active=1 AND approval_status='PENDING'",
                    (staff_id,),
                ).fetchone()
                if row:
                    pending.append(staff_id)
            if not pending:
                QMessageBox.information(self, "Nothing to approve", "No selected staff are pending approval.")
                return
            if QMessageBox.question(
                self, "Confirm staff approval", f"Approve {len(pending)} pending staff member(s)?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) != QMessageBox.StandardButton.Yes:
                return
            service = StaffService(connection)
            approved = sum(1 for sid in pending if service.approve_staff(sid))
        self.refresh_staff()
        QMessageBox.information(self, "Approval complete", f"Approved {approved} staff member(s).")

    def reject_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            QMessageBox.warning(self, "Select staff", "Select one or more staff records first.")
            return
        if QMessageBox.question(
            self, "Confirm rejection",
            f"Reject {len(ids)} selected staff member(s), including already-approved staff?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                service = StaffService(connection)
                rejected = sum(1 for sid in ids if service.reject_staff(sid))
            self.refresh_staff()
            QMessageBox.information(self, "Rejection complete", f"Rejected {rejected} staff member(s).")
        except Exception as exc:
            QMessageBox.critical(self, "Staff rejection failed", str(exc))

    def delete_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            QMessageBox.warning(self, "Select staff", "Select one or more staff records first.")
            return
        if QMessageBox.warning(
            self, "Permanently delete staff",
            f"Permanently delete {len(ids)} selected staff record(s) and linked event assignments? "
            "This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                service = StaffService(connection)
                deleted = sum(1 for sid in ids if service.delete_staff(sid))
            self.clear_form()
            self.refresh_staff()
            QMessageBox.information(self, "Staff deleted", f"Deleted {deleted} staff record(s).")
        except Exception as exc:
            QMessageBox.critical(self, "Staff deletion failed", str(exc))

    def edit_games(self) -> None:
        ids = self._selected_ids()
        if len(ids) != 1:
            QMessageBox.warning(self, "Select one staff member", "Select exactly one staff member to edit games.")
            return
        staff_id = ids[0]
        try:
            with get_connection() as connection:
                staff = connection.execute(
                    "SELECT * FROM staff_members WHERE id=? AND is_active=1", (staff_id,)
                ).fetchone()
                if staff is None:
                    raise ValueError("Active staff record not found.")
                if staff["staff_category"] != "PARTICIPATING_FACULTY":
                    raise ValueError(
                        "Only Participating Faculty can be assigned staff games. "
                        "Officiating staff do not have game entries."
                    )
                service = StaffService(connection)
                events = service.list_staff_events(staff["gender"])
                current_rows = connection.execute(
                    """SELECT a.id, a.staff_event_id, cl.code AS level_code
                       FROM staff_event_assignments a
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE a.staff_id=?""", (staff_id,)
                ).fetchall()
                levels = [str(row["code"]).upper() for row in connection.execute(
                    "SELECT code FROM competition_levels ORDER BY id"
                ).fetchall()]
            if not events:
                QMessageBox.information(self, "No games", "No active staff games are configured for this gender.")
                return
            current = {(str(row["level_code"]).upper(), int(row["staff_event_id"])): int(row["id"])
                       for row in current_rows}
            selected = {event_id for (_level, event_id) in current}
            dialog = QDialog(self)
            dialog.setWindowTitle(f'Staff games · {staff["full_name"]}')
            dialog.resize(520, 620)
            layout = QVBoxLayout(dialog)
            layout.addWidget(QLabel(f'{staff["full_name"]} · {staff["staff_code"] or "No CFMS ID"}'))
            layout.addWidget(QLabel("Choose games once; the selection applies to both Regional and State."))
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            body = QWidget()
            body_layout = QVBoxLayout(body)
            checks: dict[int, QCheckBox] = {}
            for event in events:
                event_id = int(event["id"])
                check = QCheckBox(str(event["event_name"]))
                check.setChecked(event_id in selected)
                checks[event_id] = check
                body_layout.addWidget(check)
            body_layout.addStretch(1)
            scroll.setWidget(body)
            layout.addWidget(scroll, 1)
            buttons = QHBoxLayout()
            save = QPushButton("Save Games")
            cancel = QPushButton("Cancel")
            buttons.addWidget(save)
            buttons.addWidget(cancel)
            layout.addLayout(buttons)
            cancel.clicked.connect(dialog.reject)

            def save_games() -> None:
                chosen = {event_id for event_id, check in checks.items() if check.isChecked()}
                try:
                    with get_connection() as connection:
                        service = StaffService(connection)
                        current_rows = connection.execute(
                            """SELECT a.id, a.staff_event_id, cl.code AS level_code
                               FROM staff_event_assignments a
                               JOIN competition_levels cl ON cl.id=a.competition_level_id
                               WHERE a.staff_id=?""", (staff_id,)
                        ).fetchall()
                        existing = {(str(row["level_code"]).upper(), int(row["staff_event_id"])):
                                    int(row["id"]) for row in current_rows}
                        connection.execute("SAVEPOINT edit_staff_games")
                        try:
                            for level_code in levels:
                                for event_id in checks:
                                    key = (level_code, event_id)
                                    if key in existing and event_id not in chosen:
                                        assignment_id = existing[key]
                                        connection.execute(
                                            "DELETE FROM staff_event_chest_numbers WHERE assignment_id=?",
                                            (assignment_id,),
                                        )
                                        connection.execute(
                                            "DELETE FROM staff_event_assignments WHERE id=?", (assignment_id,)
                                        )
                                    elif key not in existing and event_id in chosen:
                                        service.assign_event(
                                            staff_id=staff_id, staff_event_id=event_id,
                                            competition_level=level_code,
                                        )
                            connection.execute("RELEASE SAVEPOINT edit_staff_games")
                        except Exception:
                            connection.execute("ROLLBACK TO SAVEPOINT edit_staff_games")
                            connection.execute("RELEASE SAVEPOINT edit_staff_games")
                            raise
                    dialog.accept()
                    self.refresh_staff()
                except Exception as exc:
                    QMessageBox.critical(dialog, "Game update failed", str(exc))

            save.clicked.connect(save_games)
            cancel.clicked.connect(dialog.reject)
            dialog.exec()
        except Exception as exc:
            QMessageBox.critical(self, "Could not edit staff games", str(exc))

class StudentManagementDialog(QDialog):
    """Qt participant management backed by the existing student services and schema."""

    HEADERS = ("PIN", "Participant", "College", "Gender", "DOB", "Year / Branch",
               "Mobile", "Sports", "Games", "Approval")

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Student Management · IPSGM")
        self.resize(1500, 850)
        self.setMinimumSize(980, 620)
        self.selected_student_id: int | None = None
        self.college_rows = CollegeService().list_colleges()
        self.college_ids = {f'{row["college_code"]} · {row["name"]}': int(row["id"])
                            for row in self.college_rows}
        self._build()
        self.refresh_students()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        heading = QLabel("Student Management")
        heading.setObjectName("sectionTitle")
        root.addWidget(heading)
        root.addWidget(QLabel("Review registrations, manage sports and games, and check eligibility."))

        form = QHBoxLayout()
        self.pin = QLineEdit()
        self.pin.setPlaceholderText("PIN number")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Participant name")
        self.dob = QLineEdit()
        self.dob.setPlaceholderText("DOB (YYYY-MM-DD)")
        self.branch = QLineEdit()
        self.branch.setPlaceholderText("Year / Branch")
        self.mobile = QLineEdit()
        self.mobile.setPlaceholderText("Mobile")
        self.gender = QComboBox()
        self.gender.addItems(["Male", "Female", "Other"])
        self.college = QComboBox()
        self.college.addItems(list(self.college_ids))
        for widget in (self.pin, self.name, self.dob, self.branch, self.mobile,
                       self.gender, self.college):
            form.addWidget(widget, 1)
        root.addLayout(form)

        actions = QHBoxLayout()
        self.save_button = QPushButton("Add Student")
        self.save_button.setObjectName("primaryButton")
        self.save_button.clicked.connect(self.save_student)
        actions.addWidget(self.save_button)
        for label, handler in (
            ("Approve Selected", self.approve_selected),
            ("Reject Selected", self.reject_selected),
            ("Select All", self.select_all),
            ("Edit Sports / Games", self.edit_events),
            ("Delete Selected", self.delete_selected),
            ("Clear Form", self.clear_form),
        ):
            button = QPushButton(label)
            if label == "Delete Selected":
                button.setObjectName("dangerButton")
            button.clicked.connect(handler)
            actions.addWidget(button)
        root.addLayout(actions)

        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search PIN or participant name…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_students)
        filters.addWidget(self.search, 2)
        self.college_filter = QComboBox()
        self.college_filter.addItem("All Colleges")
        self.college_filter.addItems(list(self.college_ids))
        self.college_filter.currentIndexChanged.connect(self.refresh_students)
        filters.addWidget(self.college_filter, 2)
        self.level = QComboBox()
        self.level.addItems(["Regional", "State"])
        self.level.currentIndexChanged.connect(self.refresh_students)
        filters.addWidget(self.level)
        self.count_label = QLabel("0 participants")
        filters.addWidget(self.count_label)
        root.addLayout(filters)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.cellClicked.connect(self._load_selected_form)
        self.table.cellDoubleClicked.connect(self.show_eligibility)
        root.addWidget(self.table, 1)

    def refresh_students(self, *_args: Any) -> None:
        try:
            college_id = self.college_ids.get(self.college_filter.currentText())
            with get_connection() as connection:
                rows = StudentRepository(connection).list(
                    college_id=college_id, search=self.search.text().strip()
                )
                assignments = connection.execute(
                    """SELECT a.student_id, e.event_name, e.sport_type
                       FROM event_assignments a JOIN events e ON e.id=a.event_id
                       WHERE a.is_active=1 ORDER BY e.event_name"""
                ).fetchall()
                preferences = connection.execute(
                    """SELECT p.student_id, p.source_event_name, p.match_status,
                              e.event_name, e.sport_type
                       FROM participant_event_preferences p
                       LEFT JOIN events e ON e.id=p.event_id
                       ORDER BY p.source_event_name"""
                ).fetchall()
            labels: dict[int, dict[str, list[str]]] = {}
            for row in assignments:
                bucket = "sports" if str(row["sport_type"]).casefold() == "athletics" else "games"
                target = labels.setdefault(int(row["student_id"]), {"sports": [], "games": []})[bucket]
                if row["event_name"] not in target:
                    target.append(row["event_name"])
            for row in preferences:
                sid = int(row["student_id"])
                source = str(row["source_event_name"] or "")
                bucket = ("sports" if source.casefold().startswith("sports:") else
                          "games" if source.casefold().startswith("games:") else
                          "sports" if str(row["sport_type"] or "").casefold() == "athletics" else "games")
                label = str(row["event_name"] or source.split(":", 1)[-1].strip())
                target = labels.setdefault(sid, {"sports": [], "games": []})[bucket]
                if label and label not in target:
                    target.append(label)
            self.table.setUpdatesEnabled(False)
            self.table.setRowCount(len(rows))
            for row_index, row in enumerate(rows):
                sid = int(row["id"])
                status = str(row["approval_status"] or "PENDING").upper()
                values = (
                    row["pin_number"], row["participant_name"], row["college_name"],
                    row["gender"] or "", row["date_of_birth"] or "",
                    row["year_or_branch"] or "", row["mobile"] or "",
                    ", ".join(labels.get(sid, {}).get("sports", [])) or "—",
                    ", ".join(labels.get(sid, {}).get("games", [])) or "—", status,
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if column == 0:
                        item.setData(Qt.ItemDataRole.UserRole, sid)
                    if column == 9:
                        colors = {"APPROVED": ("#dcfce7", "#166534"),
                                  "PENDING": ("#fef3c7", "#92400e"),
                                  "REJECTED": ("#fee2e2", "#991b1b")}
                        bg, fg = colors.get(status, colors["PENDING"])
                        item.setBackground(QColor(bg))
                        item.setForeground(QColor(fg))
                    self.table.setItem(row_index, column, item)
            self.table.setUpdatesEnabled(True)
            self.count_label.setText(f"{len(rows)} participants")
        except Exception as exc:
            QMessageBox.critical(self, "Student list failed", str(exc))

    def _selected_ids(self) -> list[int]:
        result = []
        for index in self.table.selectionModel().selectedRows():
            item = self.table.item(index.row(), 0)
            if item is not None:
                value = item.data(Qt.ItemDataRole.UserRole)
                if value is not None:
                    result.append(int(value))
        return list(dict.fromkeys(result))

    def _load_selected_form(self, row_index: int, _column: int) -> None:
        item = self.table.item(row_index, 0)
        if item is None:
            return
        student_id = int(item.data(Qt.ItemDataRole.UserRole))
        try:
            with get_connection() as connection:
                row = StudentRepository(connection).get(student_id)
            if row is None or not row["is_active"]:
                return
            self.selected_student_id = student_id
            self.pin.setText(str(row["pin_number"]))
            self.pin.setEnabled(False)
            self.name.setText(str(row["participant_name"] or ""))
            self.dob.setText(str(row["date_of_birth"] or ""))
            self.branch.setText(str(row["year_or_branch"] or ""))
            self.mobile.setText(str(row["mobile"] or ""))
            self.gender.setCurrentText(str(row["gender"] or "Male"))
            self.college.setCurrentText(next(
                (label for label, cid in self.college_ids.items() if cid == int(row["college_id"])), ""
            ))
            self.save_button.setText("Update Student")
        except Exception as exc:
            QMessageBox.critical(self, "Student load failed", str(exc))

    def save_student(self) -> None:
        try:
            payload = {
                "participant_name": self.name.text().strip(),
                "gender": self.gender.currentText(),
                "date_of_birth": self.dob.text().strip(),
                "year_or_branch": self.branch.text().strip(),
                "mobile": self.mobile.text().strip(),
            }
            with get_connection() as connection:
                service = StudentService(connection)
                if self.selected_student_id is None:
                    college_id = self.college_ids.get(self.college.currentText())
                    if college_id is None:
                        raise ValueError("Select a college before adding a student.")
                    payload.update({"college_id": college_id, "pin_number": self.pin.text().strip()})
                    service.create_student(payload)
                    message = "Student record created."
                else:
                    service.update_student(self.selected_student_id, payload)
                    message = "Student record updated."
            QMessageBox.information(self, "Student saved", message)
            self.clear_form()
            self.refresh_students()
        except ValueError as exc:
            QMessageBox.warning(self, "Validation error", str(exc))
        except Exception as exc:
            QMessageBox.critical(self, "Student save failed", str(exc))

    def clear_form(self) -> None:
        self.selected_student_id = None
        self.pin.setEnabled(True)
        for field in (self.pin, self.name, self.dob, self.branch, self.mobile):
            field.clear()
        self.gender.setCurrentIndex(0)
        self.save_button.setText("Add Student")
        self.table.clearSelection()

    def select_all(self) -> None:
        self.table.selectAll()

    def approve_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            QMessageBox.warning(self, "Select students", "Select one or more students first.")
            return
        if QMessageBox.question(
            self, "Confirm approval", f"Approve {len(ids)} selected student(s)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        approved, blocked = 0, []
        try:
            with get_connection() as connection:
                service = StudentService(connection)
                for student_id in ids:
                    try:
                        service.approve_student(student_id, self.level.currentText())
                        approved += 1
                    except ValueError as exc:
                        row = StudentRepository(connection).get(student_id)
                        pin = row["pin_number"] if row else str(student_id)
                        blocked.append(f"{pin}: {exc}")
            self.refresh_students()
            summary = f"Approved {approved} student(s)."
            if blocked:
                summary += "\n\nNot approved:\n" + "\n".join(blocked[:12])
                if len(blocked) > 12:
                    summary += f"\n…and {len(blocked) - 12} more."
            QMessageBox.information(self, "Approval result", summary)
        except Exception as exc:
            QMessageBox.critical(self, "Approval failed", str(exc))

    def reject_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            QMessageBox.warning(self, "Select students", "Select one or more students first.")
            return
        if QMessageBox.question(
            self, "Confirm rejection",
            f"Reject {len(ids)} selected student(s), including approved records?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                service = StudentService(connection)
                rejected = sum(1 for student_id in ids if service.reject_student(student_id))
            self.refresh_students()
            QMessageBox.information(self, "Rejection complete", f"Rejected {rejected} student(s).")
        except Exception as exc:
            QMessageBox.critical(self, "Rejection failed", str(exc))

    def delete_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            QMessageBox.warning(self, "Select students", "Select one or more students first.")
            return
        if QMessageBox.warning(
            self, "Permanently delete students",
            f"Permanently delete {len(ids)} selected student record(s) and linked event choices, "
            "assignments and eligibility history? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                service = StudentService(connection)
                deleted = sum(1 for student_id in ids if service.delete_student(student_id))
            self.clear_form()
            self.refresh_students()
            QMessageBox.information(self, "Students deleted", f"Deleted {deleted} student record(s).")
        except Exception as exc:
            QMessageBox.critical(self, "Student deletion failed", str(exc))

    def show_eligibility(self, row_index: int, _column: int) -> None:
        item = self.table.item(row_index, 0)
        if item is None:
            return
        student_id = int(item.data(Qt.ItemDataRole.UserRole))
        try:
            with get_connection() as connection:
                result = StudentService(connection).evaluate_eligibility(
                    student_id, self.level.currentText()
                )
            status = result.get("status", "UNKNOWN")
            details = result.get("errors", []) + result.get("reviews", [])
            if not details:
                details = result.get("passed", []) or ["No eligibility issues were returned."]
            QMessageBox.information(
                self, f"{self.level.currentText()} eligibility · {status}",
                "\n".join(f"• {value}" for value in details),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Eligibility check failed", str(exc))

    def edit_events(self) -> None:
        ids = self._selected_ids()
        if len(ids) != 1:
            QMessageBox.warning(self, "Select one student", "Select exactly one student to edit sports and games.")
            return
        student_id = ids[0]
        try:
            with get_connection() as connection:
                student = StudentRepository(connection).get(student_id)
                if student is None or not student["is_active"]:
                    raise ValueError("Active student record not found.")
                events = connection.execute(
                    """SELECT id, event_name, sport_type, gender_category
                       FROM events WHERE is_active=1
                         AND (gender_category='Mixed' OR gender_category=? OR gender_category='Open')
                       ORDER BY sport_type, event_name""", (student["gender"],)
                ).fetchall()
                preferences = connection.execute(
                    """SELECT DISTINCT event_id FROM participant_event_preferences
                       WHERE student_id=? AND event_id IS NOT NULL
                         AND match_status IN ('MATCHED','ASSIGNED')""", (student_id,)
                ).fetchall()
                assignments = connection.execute(
                    "SELECT DISTINCT event_id FROM event_assignments WHERE student_id=? AND is_active=1",
                    (student_id,),
                ).fetchall()
                selected_ids = {int(row["event_id"]) for row in preferences}
                selected_ids.update(int(row["event_id"]) for row in assignments)
                batch = connection.execute(
                    """SELECT import_batch_id FROM participant_event_preferences
                       WHERE student_id=? ORDER BY id LIMIT 1""", (student_id,)
                ).fetchone()
                if batch is None:
                    batch = connection.execute(
                        "SELECT source_import_batch AS import_batch_id FROM students WHERE id=?",
                        (student_id,),
                    ).fetchone()
                batch_id = batch["import_batch_id"] if batch else None
            if not events:
                QMessageBox.information(self, "No events", "No active events are configured for this student's gender.")
                return
            dialog = QDialog(self)
            dialog.setWindowTitle(f'Sports / Games · {student["participant_name"]}')
            dialog.resize(540, 650)
            layout = QVBoxLayout(dialog)
            layout.addWidget(QLabel(f'{student["participant_name"]} · {student["pin_number"]}'))
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            body = QWidget()
            body_layout = QVBoxLayout(body)
            checks: dict[int, QCheckBox] = {}
            for event in events:
                event_id = int(event["id"])
                kind = "Sport" if str(event["sport_type"]).casefold() == "athletics" else "Game"
                check = QCheckBox(f'{kind} · {event["event_name"]}')
                check.setChecked(event_id in selected_ids)
                checks[event_id] = check
                body_layout.addWidget(check)
            body_layout.addStretch(1)
            scroll.setWidget(body)
            layout.addWidget(scroll, 1)
            save = QPushButton("Save Choices")
            cancel = QPushButton("Cancel")
            buttons = QHBoxLayout()
            buttons.addWidget(save)
            buttons.addWidget(cancel)
            layout.addLayout(buttons)
            cancel.clicked.connect(dialog.reject)

            def save_choices() -> None:
                chosen = {event_id for event_id, check in checks.items() if check.isChecked()}
                try:
                    with get_connection() as connection:
                        if chosen and not batch_id:
                            raise ValueError("This student has no import batch linked. Re-import the student workbook before editing event choices.")
                        if batch_id and connection.execute(
                            "SELECT id FROM import_batches WHERE id=?", (batch_id,)
                        ).fetchone() is None:
                            raise ValueError("The student's original import batch is unavailable. Re-import the student workbook first.")
                        old_preferences = connection.execute(
                            "SELECT id, event_id FROM participant_event_preferences WHERE student_id=?",
                            (student_id,),
                        ).fetchall()
                        for old in old_preferences:
                            if old["event_id"] is None or int(old["event_id"]) not in chosen:
                                connection.execute("DELETE FROM participant_event_preferences WHERE id=?", (int(old["id"]),))
                        old_assignments = connection.execute(
                            "SELECT id, event_id FROM event_assignments WHERE student_id=? AND is_active=1",
                            (student_id,),
                        ).fetchall()
                        for old in old_assignments:
                            if int(old["event_id"]) not in chosen:
                                connection.execute("DELETE FROM event_chest_numbers WHERE assignment_id=?", (int(old["id"]),))
                                connection.execute("DELETE FROM event_assignments WHERE id=?", (int(old["id"]),))
                        retained = {int(row["event_id"]) for row in old_preferences
                                    if row["event_id"] is not None and int(row["event_id"]) in chosen}
                        retained.update(int(row["event_id"]) for row in old_assignments
                                        if int(row["event_id"]) in chosen)
                        event_by_id = {int(event["id"]): event for event in events}
                        for event_id in chosen - retained:
                            connection.execute(
                                """INSERT INTO participant_event_preferences
                                   (student_id, import_batch_id, source_event_name, event_id, match_status)
                                   VALUES (?, ?, ?, ?, 'MATCHED')""",
                                (student_id, batch_id, event_by_id[event_id]["event_name"], event_id),
                            )
                    dialog.accept()
                    self.refresh_students()
                except Exception as exc:
                    QMessageBox.critical(dialog, "Event update failed", str(exc))

            save.clicked.connect(save_choices)
            dialog.exec()
        except Exception as exc:
            QMessageBox.critical(self, "Could not edit events", str(exc))

def create_application() -> QApplication:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("IPSGM Management")
    app.setOrganizationName("IPSGM")
    return app


class ChestNumberAllocatorDialog(QDialog):
    """Competition-wide random chest numbers for approved, paid athletics students."""

    HEADERS = ("Student PIN", "Student", "College", "Sports / Events", "Chest Number", "Allocation Status")

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Chest Number Allocator · IPSGM")
        self.resize(1380, 800)
        self.setMinimumSize(980, 620)
        colleges = CollegeService().list_colleges()
        self.college_ids = {f'{row["college_code"]} · {row["name"]}': int(row["id"])
                            for row in colleges}
        self.row_students: dict[int, int] = {}
        self._build()
        self.refresh_candidates()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        heading = QLabel("Chest Number Allocator")
        heading.setObjectName("sectionTitle")
        root.addWidget(heading)
        root.addWidget(QLabel(
            "Each athletics participant receives one unique random whole number for the entire meet. "
            "The same number is used across their sports events; existing numbers are never changed."
        ))

        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search PIN, student, college or sport…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_candidates)
        toolbar.addWidget(self.search, 2)
        self.college_filter = QComboBox()
        self.college_filter.addItem("All Colleges")
        self.college_filter.addItems(list(self.college_ids))
        self.college_filter.currentIndexChanged.connect(self.refresh_candidates)
        toolbar.addWidget(self.college_filter, 2)
        select_ready = QPushButton("Select All Ready")
        select_ready.clicked.connect(self.select_all_eligible)
        toolbar.addWidget(select_ready)
        allocate = QPushButton("Allocate Selected")
        allocate.setObjectName("primaryButton")
        allocate.clicked.connect(self.allocate_selected)
        toolbar.addWidget(allocate)
        export = QPushButton("Export Excel")
        export.clicked.connect(self.export_allocations)
        toolbar.addWidget(export)
        root.addLayout(toolbar)

        self.status = QLabel("Loading participants…")
        root.addWidget(self.status)
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

    def refresh_candidates(self, *_args: Any) -> None:
        try:
            college_id = self.college_ids.get(self.college_filter.currentText())
            clauses = [
                "s.is_active=1",
                "(assigned_event.id IS NOT NULL OR preferred_event.id IS NOT NULL)",
            ]
            params: list[Any] = []
            if college_id is not None:
                clauses.append("s.college_id=?")
                params.append(college_id)
            search = self.search.text().strip()
            if search:
                clauses.append(
                    "(s.pin_number LIKE ? OR s.participant_name LIKE ? OR c.college_code LIKE ? "
                    "OR c.name LIKE ? OR assigned_event.event_name LIKE ? OR preferred_event.event_name LIKE ?)"
                )
                params.extend([f"%{search}%"] * 6)
            with get_connection() as connection:
                rows = connection.execute(
                    """SELECT s.id AS student_id, s.pin_number, s.participant_name,
                              s.approval_status, s.chest_number, s.college_id,
                              c.college_code, c.name AS college_name,
                              GROUP_CONCAT(DISTINCT COALESCE(assigned_event.event_name,
                                                            preferred_event.event_name)) AS sports
                       FROM students s
                       JOIN colleges c ON c.id=s.college_id
                       LEFT JOIN event_assignments a
                         ON a.student_id=s.id AND a.is_active=1
                       LEFT JOIN events assigned_event
                         ON assigned_event.id=a.event_id AND assigned_event.is_active=1
                        AND lower(assigned_event.sport_type)='athletics'
                       LEFT JOIN participant_event_preferences p
                         ON p.student_id=s.id AND p.match_status IN ('MATCHED','ASSIGNED')
                       LEFT JOIN events preferred_event
                         ON preferred_event.id=p.event_id AND preferred_event.is_active=1
                        AND lower(preferred_event.sport_type)='athletics'
                       WHERE """ + " AND ".join(clauses) + """
                         AND (assigned_event.id IS NOT NULL OR preferred_event.id IS NOT NULL)
                       GROUP BY s.id
                       ORDER BY c.college_code, s.participant_name COLLATE NOCASE""",
                    params,
                ).fetchall()
                fees = {
                    row["charge_code"]: int(row["amount_paise"])
                    for row in connection.execute(
                        """SELECT charge_code, amount_paise FROM fee_rules
                           WHERE charge_code IN ('STUDENT_REGIONAL','STUDENT_STATE')"""
                    ).fetchall()
                }
                payment_cache: dict[tuple[int, str], int] = {}
                for row in rows:
                    sid = int(row["student_id"])
                    paid_any = False
                    for level in ("REGIONAL", "STATE"):
                        required = fees.get(f"STUDENT_{level}")
                        if required is None:
                            continue
                        marker = f"PERSON_PAYMENT|STUDENT|{sid}|{level}"
                        key = (sid, level)
                        if key not in payment_cache:
                            payment = connection.execute(
                                """SELECT COALESCE(SUM(amount_paise),0) AS total
                                   FROM payment_records
                                   WHERE college_id=? AND charge_code=? AND level_code=? AND notes=?""",
                                (int(row["college_id"]), f"STUDENT_{level}", level, marker),
                            ).fetchone()
                            payment_cache[key] = int(payment["total"])
                        if payment_cache[key] >= required:
                            paid_any = True
                            break
                    if row["approval_status"] != "APPROVED":
                        state = "Pending approval"
                    elif row["chest_number"] is not None:
                        state = "Allocated"
                    elif not paid_any:
                        state = "Payment pending"
                    else:
                        state = "Ready to allocate"
                    display = (
                        row["pin_number"], row["participant_name"],
                        f'{row["college_code"]} · {row["college_name"]}',
                        row["sports"] or "",
                        str(row["chest_number"]) if row["chest_number"] is not None else "",
                        state,
                    )
                    table_row = self.table.rowCount()
                    self.table.insertRow(table_row)
                    for col, value in enumerate(display):
                        item = QTableWidgetItem(str(value or ""))
                        if col in (0, 4, 5):
                            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                        if col == 5:
                            color = {
                                "Allocated": "#167a43",
                                "Ready to allocate": "#1767b1",
                                "Payment pending": "#a66a00",
                                "Pending approval": "#a33a3a",
                            }.get(state, "#334155")
                            item.setForeground(QColor(color))
                        self.table.setItem(table_row, col, item)
                    self.table.item(table_row, 0).setData(
                        Qt.ItemDataRole.UserRole, sid
                    )
            allocated = sum(
                self.table.item(row, 5).text() == "Allocated"
                for row in range(self.table.rowCount())
            )
            ready = sum(
                self.table.item(row, 5).text() == "Ready to allocate"
                for row in range(self.table.rowCount())
            )
            self.status.setText(
                f"{self.table.rowCount()} unique athletics participants · "
                f"{allocated} already numbered · {ready} ready to allocate"
            )
        except Exception as exc:
            QMessageBox.critical(self, "Allocator refresh failed", str(exc))

    def select_all_eligible(self) -> None:
        self.table.clearSelection()
        for row in range(self.table.rowCount()):
            if self.table.item(row, 5).text() == "Ready to allocate":
                self.table.selectRow(row)

    def allocate_selected(self) -> None:
        student_ids = []
        for index in self.table.selectionModel().selectedRows():
            row = index.row()
            if self.table.item(row, 5).text() == "Ready to allocate":
                student_ids.append(int(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)))
        if not student_ids:
            QMessageBox.warning(
                self, "Select participants",
                "Select approved, fully paid athletics students that are ready for allocation."
            )
            return
        if QMessageBox.question(
            self, "Confirm chest-number allocation",
            f"Allocate one unique random whole number to {len(student_ids)} selected student(s)?\n"
            "Existing chest numbers will not change.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                outcomes = ParticipantAssignmentService(connection).allocate_chest_numbers(student_ids)
            self.refresh_candidates()
            QMessageBox.information(
                self, "Allocation complete",
                f"Chest numbers allocated / confirmed for {len(outcomes)} student(s)."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Allocation failed", str(exc))

    def export_allocations(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export chest-number allocation list",
            "IPSGM_Chest_Number_Allocations.xlsx", "Excel workbook (*.xlsx)"
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Chest Numbers"
            sheet.append(list(self.HEADERS))
            for row in range(self.table.rowCount()):
                sheet.append([
                    self.table.item(row, col).text() if self.table.item(row, col) else ""
                    for col in range(self.table.columnCount())
                ])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for cells in sheet.columns:
                letter = cells[0].column_letter
                sheet.column_dimensions[letter].width = min(
                    42, max(12, max(len(str(cell.value or "")) for cell in cells) + 2)
                )
            workbook.save(path)
            QMessageBox.information(
                self, "Export complete",
                f"Exported {self.table.rowCount()} participant rows to Excel."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
