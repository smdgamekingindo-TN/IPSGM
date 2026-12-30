"""Production PySide6 dashboard for the IPSGM desktop application.

The Qt presentation layer reuses the established service and SQLite contracts.
It does not introduce a second schema or duplicate business-rule implementation.
"""
from __future__ import annotations

from typing import Any

from ipsgm.app_settings import meet_level
from ipsgm.ui.qt_responsive import add_workspace_table, WrapRow, ScrollBody, fit_window
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QShortcut, QKeySequence
from PySide6.QtWidgets import QTableView
from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.ui.qt_chest import ChestNumberAllocatorDialog
from ipsgm.ui.qt_guide import MeetGuide
from ipsgm.ui.directory import CollegeRow, COLUMNS
from ipsgm.ui.qt_directory import DirectoryModel, CollegeEditor
from ipsgm.ui.qt_theme import nav_icon
from ipsgm.ui.qt_motion import MeetBanner, NavigationButton, SlidingEditor
from openpyxl import Workbook
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QCheckBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.student_service import StudentService, student_age_check
from ipsgm.repositories.student_repository import StudentRepository
from ipsgm.services.staff_service import StaffService
from ipsgm.services.participant_assignment_service import ParticipantAssignmentService
from ipsgm.ui.qt_excel import add_excel_actions
from ipsgm.ui.qt_settings_dialog import QtSettingsDialog, StaffEventSettings
from ipsgm.ui.qt_workspace import prepare_workspace, show_window
from ipsgm.ui.qt_theme import apply_theme
from ipsgm.app_settings import load_app_settings
from ipsgm.ui.qt_money_dialog import QtMoneyCalculatorDialog
from ipsgm.ui.qt_room_dialog import QtRoomAllocationDialog
from ipsgm.ui.qt_points_dialog import QtPointsEntryDialog
from ipsgm.ui.qt_event_selection_dialog import QtEventSelectionDialog
from ipsgm.ui.qt_database_backup_dialog import QtDatabaseBackupDialog


class _WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _DashboardLoadWorker(QRunnable):
    def __init__(self) -> None:
        super().__init__()
        self.signals = _WorkerSignals()

    def run(self) -> None:
        try:
            colleges = CollegeService().list_colleges()
            with get_connection() as connection:
                rooms = connection.execute(
                    """SELECT DISTINCT a.participant_college_id, r.room_number
                       FROM room_allocations a
                       JOIN accommodation_rooms r ON r.id=a.room_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE r.is_active=1 AND cl.code=?
                       ORDER BY a.participant_college_id, r.room_number""", (meet_level().upper(),)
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

    def refresh_data(self):
        self.refresh_dashboard()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("IPSGM Management")
        self.resize(1360, 860)
        self.setMinimumSize(600, 385)
        self.colleges = CollegeService()
        self.thread_pool = QThreadPool.globalInstance()
        self._load_worker: _DashboardLoadWorker | None = None
        self._build_ui()
        fit_window(self)
        self.refresh_dashboard()

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(ScrollBody(root))
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        rail = QScrollArea()
        rail.setWidgetResizable(True)
        rail.setFixedWidth(215)
        rail.setFrameShape(QFrame.Shape.NoFrame)
        rail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        rail.setWidget(sidebar)
        shell.addWidget(rail)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 22, 12, 16)
        side.setSpacing(3)
        identity = QHBoxLayout()
        identity.setContentsMargins(8, 0, 0, 0)
        mark = QLabel()
        mark.setPixmap(nav_icon("trophy", "#69E9CD").pixmap(29, 29))
        identity.addWidget(mark)
        brand = QLabel("IPSGM")
        brand.setObjectName("brand")
        identity.addWidget(brand, 1)
        side.addLayout(identity)
        self.meet_year_label = QLabel()
        self.meet_year_label.setObjectName("sidebarFoot")
        side.addWidget(self.meet_year_label)
        for section, links in (
            ("REGISTRATION", (
                ("Students", "person", self.open_student_management),
                ("Staff", "badge", self.open_staff_management),
            )),
            ("MEET DAY", (
                ("Event Selection", "list", self.open_event_selection),
                ("Chest numbers", "number", self.open_chest_allocator),
                ("Room allocation", "bed", self.open_room_allocation),
                ("Points & results", "points", self.open_points_entry),
            )),
            ("FINANCE", (
                ("Fee calculator", "calculator", self.open_money_calculator),
            )),
            ("SYSTEM", (
                ("Database", "backup", self.open_database_backup),
                ("Settings", "settings", self.open_settings),
            )),
        ):
            heading = QLabel(section)
            heading.setObjectName("groupLabel")
            side.addWidget(heading)
            for label, icon, action in links:
                button = NavigationButton(nav_icon(icon), "  " + label.replace("&", "&&"))
                button.clicked.connect(action)
                side.addWidget(button)
        side.addStretch()
        local = QLabel("  ●   Offline  /  Local database")
        local.setObjectName("sidebarFoot")
        side.addWidget(local)

        main = QVBoxLayout()
        main.setContentsMargins(22, 20, 22, 10)
        main.setSpacing(16)
        shell.addLayout(main, 1)
        self.banner = MeetBanner()
        top = WrapRow(self.banner)
        top.setContentsMargins(22, 16, 22, 16)
        top.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        title = QLabel("Meet overview")
        title.setObjectName("bannerTitle")
        titles.addWidget(title)
        self.meet_subtitle = QLabel()
        self.meet_subtitle.setWordWrap(True)
        self.meet_subtitle.setObjectName("bannerSubtitle")
        self._update_meet_year_labels()
        titles.addWidget(self.meet_subtitle)
        top.addLayout(titles, 1)
        guide = QPushButton("Getting started")
        guide.setShortcut("F1")
        guide.setToolTip("Open the meet guide (F1)")
        guide.clicked.connect(self.open_guide)
        guide.setObjectName("bannerAction")
        top.addWidget(guide)
        refresh = QPushButton("Refresh")
        refresh.setShortcut("F5")
        refresh.setToolTip("Reload meet data (F5)")
        refresh.clicked.connect(self.refresh_dashboard)
        refresh.setObjectName("bannerAction")
        top.addWidget(refresh)
        add = QPushButton("+  Add college")
        add.setShortcut("Ctrl+N")
        add.setObjectName("bannerPrimary")
        add.clicked.connect(lambda: self.edit_college(False))
        top.addWidget(add)
        main.addWidget(self.banner)

        cards = WrapRow()
        self.stat_labels = []
        cards.setSpacing(12)
        for caption, icon, color, tint in (
            ("Colleges", "college", "#2259BD", "#E4EDFF"),
            ("Students", "person", "#087C69", "#DCF8EF"),
            ("Staff", "badge", "#7548C2", "#F0E9FF"),
            ("Chest numbers", "number", "#AC5C14", "#FFF0D9"),
        ):
            card = QFrame()
            card.setObjectName("statCard")
            box = QHBoxLayout(card)
            box.setContentsMargins(15, 13, 15, 13)
            stack = QVBoxLayout()
            stack.setSpacing(3)
            label = QLabel(caption)
            label.setObjectName("muted")
            stack.addWidget(label)
            value = QLabel("—")
            value.setObjectName("metric")
            stack.addWidget(value)
            box.addLayout(stack, 1)
            symbol = QLabel()
            symbol.setFixedSize(38, 38)
            symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
            symbol.setStyleSheet(f"background: {tint}; border-radius: 12px;")
            symbol.setPixmap(nav_icon(icon, color).pixmap(22, 22))
            box.addWidget(symbol)
            self.stat_labels.append(value)
            cards.addWidget(card, 1)
        main.addLayout(cards)

        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(12)
        main.addWidget(panel, 1)
        toolbar = WrapRow()
        heading = QLabel("College directory")
        heading.setObjectName("sectionTitle")
        toolbar.addWidget(heading)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Find a college, room or contact…")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setAccessibleName("Search colleges")
        self.search_input.setMaximumWidth(430)
        toolbar.addWidget(self.search_input, 1)
        self.group = Dropdown()
        self.group.addItems(["All colleges", "No rooms", "No students"])
        toolbar.addWidget(self.group)
        self.welcome = QWidget()
        first = QVBoxLayout(self.welcome)
        first.addStretch()
        heading = QLabel("Start with a college")
        heading.setObjectName("sectionTitle")
        first.addWidget(heading, 0, Qt.AlignmentFlag.AlignHCenter)
        hint = QLabel("Enter a college code and name, or import an entry form in Students.")
        hint.setObjectName("muted")
        first.addWidget(hint, 0, Qt.AlignmentFlag.AlignHCenter)
        options = QHBoxLayout()
        options.addStretch()
        for label, action in (("Add first college", lambda: self.edit_college(False)),
                              ("Students", self.open_student_management),
                              ("View guide", self.open_guide)):
            button = QPushButton(label)
            if label == "Add first college":
                button.setObjectName("primaryButton")
            button.clicked.connect(action)
            options.addWidget(button)
        options.addStretch()
        first.addLayout(options)
        first.addStretch()
        layout.addWidget(self.welcome, 1)
        self.welcome.hide()
        self.toolbar = QWidget()
        self.toolbar.setLayout(toolbar)
        toolbar.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toolbar)

        self.model = DirectoryModel(self)
        self.model.rooms_header = f"{meet_level()} Rooms"
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        for index, (_, _, width) in enumerate(COLUMNS):
            self.table.setColumnWidth(index, width)
        self.table.horizontalHeader().setMinimumSectionSize(66)
        self.table.setColumnWidth(1, 208)
        self.table.setColumnWidth(6, 126)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.activated.connect(self.open_participants)
        layout.addWidget(self.table, 1)
        self.empty = QLabel("Loading colleges…")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.table.hide()
        footer = WrapRow()
        self.result_count = QLabel()
        self.result_count.setObjectName("muted")
        footer.addWidget(self.result_count, 1)
        self.row_buttons = []
        for text, callback in (("Participants", self.open_participants),
                               ("Edit", lambda: self.edit_college(True)),
                               ("Delete", self.delete_selected_college)):
            button = QPushButton(text)
            button.clicked.connect(callback)
            button.setEnabled(False)
            if text == "Delete":
                button.setObjectName("dangerButton")
            self.row_buttons.append(button)
            footer.addWidget(button)
        self.footer = QWidget()
        footer.setContentsMargins(0, 0, 0, 0)
        self.footer.setLayout(footer)
        layout.addWidget(self.footer)
        self.reset_filters = QPushButton("Clear search and filters")
        self.reset_filters.clicked.connect(self.reset_directory)
        layout.addWidget(self.reset_filters, 0, Qt.AlignmentFlag.AlignHCenter)
        self.reset_filters.hide()
        self.model.modelReset.connect(self.update_directory)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.search_input.textChanged.connect(self.filter_directory)
        self.group.currentTextChanged.connect(self.filter_directory)
        QShortcut(QKeySequence.Find, self, activated=self.focus_search)
        self.statusBar().showMessage("Ctrl+F to search   ·   Ctrl+N to add a college")
        self._refresh_pending = False

    def open_guide(self):
        dialog = MeetGuide(self)
        dialog.finished.connect(lambda _: dialog.action and dialog.action())
        show_window(dialog)

    def reset_directory(self):
        self.search_input.clear()
        self.group.setCurrentIndex(0)
        self.focus_search()

    def focus_search(self):
        self.search_input.setFocus()
        self.search_input.selectAll()

    def update_selection(self):
        for button in self.row_buttons:
            button.setEnabled(self._selected_id() is not None)

    def filter_directory(self):
        self.model.query = self.search_input.text()
        self.model.group = self.group.currentText()
        self.model.rebuild()

    def update_directory(self):
        visible = len(self.model.rows)
        total = len(self.model.records)
        self.table.setVisible(bool(visible))
        self.welcome.setVisible(not total)
        self.toolbar.setVisible(bool(total))
        self.footer.setVisible(bool(visible))
        self.empty.setVisible(bool(total and not visible))
        self.reset_filters.setVisible(bool(total and not visible))
        self.empty.setText("No colleges match your search and filter.")
        self.result_count.setText(f"{visible} of {total} colleges")
        self.update_selection()

    def _update_meet_year_labels(self) -> None:
        year = int(load_app_settings()["meet_year"])
        self.meet_year_label.setText(f"  Season  {year}–{str(year + 1)[-2:]}")
        self.meet_subtitle.setText(f"Inter Polytechnic Sports & Games Meet · {meet_level()} · {year}–{str(year + 1)[-2:]}")

    def open_settings(self) -> None:
        dialog = QtSettingsDialog(self)
        clear = QPushButton("Clear all meet data…")
        clear.setObjectName("dangerButton")
        clear.clicked.connect(self.clear_all_data)
        dialog.layout().addWidget(clear)
        dialog.settings_saved.connect(self._settings_updated)
        show_window(dialog)

    def _settings_updated(self, settings: dict[str, Any]) -> None:
        apply_theme(str(settings.get("theme", "light")))
        self._update_meet_year_labels()
        self.model.rooms_header = f"{meet_level()} Rooms"
        self.statusBar().showMessage("Settings saved", 4000)
        self.refresh_dashboard()

    def open_event_selection(self) -> None:
        self._workspace(QtEventSelectionDialog)

    def open_chest_allocator(self) -> None:
        self._workspace(ChestNumberAllocatorDialog)

    def open_money_calculator(self) -> None:
        self._workspace(QtMoneyCalculatorDialog)

    def open_room_allocation(self) -> None:
        self._workspace(QtRoomAllocationDialog)

    def open_points_entry(self) -> None:
        self._workspace(QtPointsEntryDialog)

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
            )
        except Exception as exc:
            QMessageBox.critical(self, "Clear data failed", str(exc))

    def open_database_backup(self) -> None:
        self._workspace(QtDatabaseBackupDialog)

    def open_student_management(self) -> None:
        self._workspace(StudentManagementDialog)

    def open_staff_management(self) -> None:
        self._workspace(StaffManagementDialog)

    def refresh_dashboard(self):
        if self._load_worker is not None:
            self._refresh_pending = True
            return
        worker = _DashboardLoadWorker()
        worker.signals.finished.connect(self._apply_dashboard_data)
        worker.signals.failed.connect(self._show_load_error)
        self._load_worker = worker
        self._loading()
        self.thread_pool.start(worker)

    def _loading(self):
        self.statusBar().showMessage("Loading meet data…")

    def _finish_load(self):
        self._load_worker = None
        if self._refresh_pending:
            self._refresh_pending = False
            self.refresh_dashboard()
            return False
        return True

    @staticmethod
    def _college_rows(data):
        records = []
        for college in data["colleges"]:
            key = int(college["id"])
            students, staff = data["counts"].get(key, (0, 0))
            records.append(CollegeRow(
                key, college["college_code"], college["name"], students, staff,
                data["rooms"].get(key, ""), college["contact_person"] or "",
                college["contact_phone"] or "",
            ))
        return records

    def dashboard_ready(self):
        return self.stat_labels[0].text() != "—"

    def _apply_dashboard_data(self, data):
        if not self._finish_load():
            return
        records = self._college_rows(data)
        self.banner.animate()
        self.model.records = records
        self.model.rebuild()
        for label, value in zip(self.stat_labels, data["totals"]):
            label.setText(f"{value:,}")
        self.statusBar().showMessage(
            "Double-click a college for participants   ·   Ctrl+F to search   ·   F1 for help"
            if records else "Your records are saved on this computer. Use Backup & restore to keep a copy."
        )

    def _show_load_error(self, message):
        if self._finish_load():
            self.statusBar().showMessage("Refresh failed. Press F5 to retry.")
            self.empty.setText("Could not load colleges. Press F5 to retry.")
            QMessageBox.critical(self, "Database error", message)

    def _selected_id(self):
        selected = self.table.selectionModel().selectedRows()
        return self.model.rows[selected[0].row()].id if selected else None

    def edit_college(self, editing):
        record = None
        if editing:
            key = self._selected_id()
            if key is None:
                return
            record = self.colleges.get_college(key)
            if not record:
                self.refresh_dashboard()
                return
        dialog = CollegeEditor(self, self.colleges, record)

        def saved():
            self.reset_directory()
            self.refresh_dashboard()

        dialog.accepted.connect(saved)
        show_window(dialog)

    def delete_selected_college(self) -> None:
        college_id = self._selected_id()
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
            self.refresh_dashboard()
            QMessageBox.information(self, "College deleted", f"{label} and its linked data were deleted.")
        except Exception as exc:
            QMessageBox.critical(self, "College deletion failed", str(exc))

    def open_participants(self):
        selected = self.table.selectionModel().selectedRows()
        if selected:
            row = self.model.rows[selected[0].row()]
            self._workspace(CollegeParticipantsDialog, row.id, f"{row.code} · {row.name}")

    def _workspace(self, dialog_type, *args):
        for window in self.findChildren(dialog_type, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if window.property("retired") or (args and window.college_id != args[0]):
                continue
            # Dashboard navigation hides workspaces so their form state is
            # retained. Reopen the existing instance instead of creating a
            # duplicate and losing the user's unsaved edits.
            if window.isMinimized():
                window.showNormal()
            else:
                window.show()
            window.raise_()
            window.activateWindow()
            return
        dialog = dialog_type(self, *args)
        prepare_workspace(dialog)
        show_window(dialog)

class _ParticipantLoadWorker(QRunnable):
    def __init__(self, college_id: int, competition_level: str = "REGIONAL") -> None:
        super().__init__()
        self.college_id = college_id
        self.competition_level = str(competition_level or "REGIONAL").strip().upper()
        self.signals = _WorkerSignals()

    def run(self) -> None:
        try:
            with get_connection() as connection:
                rooms = connection.execute(
                    """SELECT DISTINCT r.room_number
                       FROM room_allocations a
                       JOIN accommodation_rooms r ON r.id=a.room_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE a.participant_college_id=? AND r.is_active=1 AND cl.code=?
                       ORDER BY r.room_number""",
                    (self.college_id, self.competition_level),
                ).fetchall()
                room_text = ", ".join(str(row["room_number"]) for row in rooms) or "Not allocated"
                students = connection.execute(
                    """SELECT pin_number AS person_code, participant_name AS full_name,
                              COALESCE(mobile, '') AS mobile,
                              COALESCE(date_of_birth, '') AS date_of_birth,
                              COALESCE(branch_department, '') AS branch,
                              COALESCE(year_of_study, '') AS year,
                              id, 'STUDENT' AS kind
                       FROM students WHERE college_id=? AND is_active=1""",
                    (self.college_id,),
                ).fetchall()
                staff = connection.execute(
                    """SELECT COALESCE(staff_code,'') AS person_code, full_name,
                              '' AS mobile, '' AS date_of_birth,
                              '' AS branch, '' AS year,
                              id, 'STAFF' AS kind
                       FROM staff_members
                       WHERE college_id=? AND is_active=1
                         AND staff_category='PARTICIPATING_FACULTY'""",
                    (self.college_id,),
                ).fetchall()
                level = self.competition_level
                rates = dict(connection.execute(
                    "SELECT charge_code, amount_paise FROM fee_rules WHERE charge_code IN (?, 'FACULTY_EVENT')",
                    (f"STUDENT_{level}",),
                ))
                paid = dict(connection.execute(
                    """SELECT notes, SUM(amount_paise) FROM payment_records
                       WHERE is_voided=0 AND college_id=? AND level_code=? AND notes LIKE 'PERSON_PAYMENT|%'
                       GROUP BY notes""",
                    (self.college_id, level),
                ))
                participating_staff = {row["staff_id"] for row in connection.execute(
                    """SELECT DISTINCT a.staff_id FROM staff_event_assignments a
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       JOIN staff_members sm ON sm.id=a.staff_id
                       WHERE sm.college_id=? AND cl.code=?""",
                    (self.college_id, level),
                )}

            data = []
            for person in list(students) + list(staff):
                kind = person["kind"]
                marker = f"PERSON_PAYMENT|{kind}|{person['id']}|{level}"
                charge = f"STUDENT_{level}" if kind == "STUDENT" else "FACULTY_EVENT"
                fee = rates.get(charge, 0)
                status = "Paid" if fee > 0 and paid.get(marker, 0) >= fee else "Unpaid"
                if kind == "STAFF" and person["id"] not in participating_staff:
                    status = "No Event"
                data.append((
                    person["person_code"] or "—",
                    person["full_name"],
                    person["mobile"] or "—",
                    person["date_of_birth"] or "—",
                    person["branch"] or "—",
                    person["year"] or "—",
                    room_text,
                    status,
                ))
            self.signals.finished.emit(data)
        except Exception as exc:
            self.signals.failed.emit(str(exc))


class CollegeParticipantsDialog(QDialog):
    """Searchable combined student and participating-faculty roster."""

    HEADERS = (
        "PIN / CFMS ID", "Name", "Mobile", "Date of Birth",
        "Branch", "Year", "Assigned Room(s)", "Payment",
    )

    def refresh_data(self):
        self._load_participants()

    def __init__(self, parent: QWidget, college_id: int, college_label: str) -> None:
        super().__init__(parent)
        self.college_id = college_id
        self.college_label = college_label
        self.HEADERS = (*self.HEADERS[:-1], f"{meet_level()} Payment")
        self.all_rows: list[tuple[str, ...]] = []
        self.thread_pool = QThreadPool.globalInstance()
        self.setWindowTitle(f"Participants · {college_label}")
        self.resize(1420, 820)
        self.setMinimumSize(900, 580)

        layout = QVBoxLayout(self)
        heading = QLabel(college_label)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        toolbar = WrapRow()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search ID, name, mobile, branch, year, room or payment…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        toolbar.addWidget(self.search, 1)
        self.level_filter = Dropdown()
        self.level_filter.addItem(meet_level())
        self.level_filter.setEnabled(False)
        self.level_filter.currentIndexChanged.connect(self._load_participants)
        toolbar.addWidget(QLabel("IPSGM level"))
        toolbar.addWidget(self.level_filter)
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
        self.table.setColumnWidth(0, 150)
        self.table.setColumnWidth(2, 120)
        self.table.setColumnWidth(3, 110)
        self.table.setColumnWidth(4, 95)
        self.table.setColumnWidth(5, 70)
        add_workspace_table(self, layout, self.table, 1)
        self.status_label = QLabel("Loading data from the existing IPSGM database…")
        layout.addWidget(self.status_label)

        self._load_participants()

    def _load_participants(self, *_args) -> None:
        self.status_label.setText(f"Loading {self.level_filter.currentText()} participant data…")
        worker = _ParticipantLoadWorker(
            self.college_id, self.level_filter.currentText().upper()
        )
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




def registration_fields(fields, *, widths=None):
    """Keep labels visible after data entry and give the college picker extra space."""
    grid = WrapRow()
    for column, (caption, widget) in enumerate(fields):
        label = QLabel(caption)
        label.setObjectName("muted")
        label.setBuddy(widget)
        widget.setAccessibleName(caption)
        field = QVBoxLayout()
        field.setSpacing(4)
        field.addWidget(label)
        field.addWidget(widget)
        widget.setMinimumWidth(175 if caption.startswith("College") else 108)
        grid.addLayout(field, widths[column] if widths else (2 if column == len(fields)-1 else 1))
    return grid


class StaffManagementDialog(QDialog):
    """Qt staff management using StaffService and existing staff-event assignments."""

    HEADERS = ("Staff Name", "College", "Gender", "Games", "Approval")

    def refresh_data(self):
        self.refresh_staff()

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
        heading = QLabel("Staff Management")
        heading.setObjectName("pageTitle")
        header = WrapRow()
        header.addWidget(heading, 1)
        rules = QPushButton("Staff event rules")
        rules.clicked.connect(self.event_settings)
        header.addWidget(rules)
        add_excel_actions(self, header, "Staff")
        root.addLayout(header)
        editor = QFrame()
        editor.setObjectName("panel")
        form = QVBoxLayout(editor)
        self.editor = SlidingEditor(editor, header, "Staff form")
        if not getattr(self.parentWidget(), "quick_rosters", False):
            root.addWidget(self.editor)

        self.name = QLineEdit()
        self.name.setPlaceholderText("Staff full name")
        self.code = QLineEdit()
        self.code.setPlaceholderText("Staff code / CFMS ID")
        self.gender = Dropdown()
        self.gender.addItems(["Male", "Female", "Other"])
        self.college = Dropdown()
        self.college.addItems(list(self.college_ids))
        self.college.setSizeAdjustPolicy(Dropdown.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.college.setPlaceholderText("Choose a college")
        self.college.setCurrentIndex(-1)
        form.addLayout(registration_fields((
            ("Full name *", self.name), ("Staff code / CFMS ID", self.code),
            ("Gender", self.gender), ("College *", self.college),
        )))

        actions = WrapRow()
        self.save_button = QPushButton("Add Staff")
        self.save_button.setMinimumWidth(self.save_button.fontMetrics().horizontalAdvance("Update Staff") + 42)
        self.save_button.setObjectName("primaryButton")
        self.save_button.clicked.connect(self.save_staff)
        form_actions = QHBoxLayout()
        form_actions.addStretch()
        clear = QPushButton("Clear Form")
        clear.clicked.connect(self.clear_form)
        form_actions.addWidget(clear)
        form_actions.addWidget(self.save_button)
        form.addLayout(form_actions)
        for label, handler in (
            ("Approve Selected", self.approve_selected),
            ("Reject Selected", self.reject_selected),
            ("Select All", self.select_all),
            ("Edit Games", self.edit_games),
            ("Delete Selected", self.delete_selected),

        ):
            button = QPushButton(label)
            if label == "Delete Selected":
                button.setObjectName("dangerButton")
            button.clicked.connect(handler)
            actions.addWidget(button)
        root.addLayout(actions)

        filters = WrapRow()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search staff name, CFMS ID…")
        self.search.setClearButtonEnabled(True)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(180)
        self.search_timer.timeout.connect(self.refresh_staff)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        filters.addWidget(self.search, 2)
        self.college_filter = Dropdown()
        self.college_filter.addItem("All Colleges")
        self.college_filter.addItems(list(self.college_ids))
        self.college_filter.currentIndexChanged.connect(self.refresh_staff)
        filters.addWidget(self.college_filter, 2)
        self.approval_filter = Dropdown()
        self.approval_filter.addItems(["All statuses", "Pending", "Approved", "Rejected"])
        self.approval_filter.setAccessibleName("Approval status")
        self.approval_filter.currentIndexChanged.connect(self.refresh_staff)
        filters.addWidget(self.approval_filter)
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
        if getattr(self.parentWidget(), "quick_rosters", False):
            from ipsgm.ui.quick_roster import QuickRoster
            self.roster = QuickRoster(self)
            root.addWidget(self.roster, 1)
            root.addWidget(self.editor)
        else:
            root.addWidget(self.table, 1)
            self.editor.reveal()

    def event_settings(self):
        dialog = StaffEventSettings(self)
        show_window(dialog)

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
                       WHERE e.is_active=1 AND cl.code=?
                       ORDER BY e.event_name""", (meet_level().upper(),)
                ).fetchall()
            game_labels: dict[int, list[str]] = {}
            for assignment in assignments:
                sid = int(assignment["staff_id"])
                label = str(assignment["event_name"])
                target = game_labels.setdefault(sid, [])
                if label not in target:
                    target.append(label)
            if self.approval_filter.currentIndex():
                target_status = self.approval_filter.currentText().upper()
                rows = [row for row in rows if (row["approval_status"] or "PENDING").upper() == target_status]
            self.table.setUpdatesEnabled(False)
            self.table.clearSelection()
            if hasattr(self, "roster"):
                self.table.setRowCount(0)
            self.table.setRowCount(len(rows))
            for row_index, row in enumerate(rows):
                sid = int(row["id"])
                status = str(row["approval_status"] or "PENDING").upper()
                values = (
                    row["full_name"], f'{row["college_code"]} · {row["college_name"]}',
                    row["gender"] or "",
                    ", ".join(game_labels.get(sid, [])) or "—", status,
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if column == 0:
                        item.setData(Qt.ItemDataRole.UserRole, sid)
                    if column == self.HEADERS.index("Approval"):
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
            self.editor.reveal()
            self.selected_staff_id = staff_id
            self.name.setText(str(row["full_name"] or ""))
            self.code.setText(str(row["staff_code"] or ""))
            self.gender.setCurrentText(str(row["gender"] or "Male"))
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
        try:
            with get_connection() as connection:
                service = StaffService(connection)
                values = {
                    "college_id": college_id,
                    "full_name": self.name.text().strip(),
                    "staff_code": self.code.text().strip() or None,
                    "gender": self.gender.currentText(),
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
        for field in (self.name, self.code):
            field.clear()
        self.gender.setCurrentIndex(0)
        self.college.setCurrentIndex(-1)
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
                levels = [meet_level().upper()]
            if not events:
                QMessageBox.information(self, "No games", "No active staff games are configured for this gender.")
                return
            current = {(str(row["level_code"]).upper(), int(row["staff_event_id"])): int(row["id"])
                       for row in current_rows}
            selected = {event_id for (level, event_id) in current if level in levels}
            dialog = QDialog(self)
            dialog.setWindowTitle(f'Staff games · {staff["full_name"]}')
            dialog.resize(520, 620)
            layout = QVBoxLayout(dialog)
            layout.addWidget(QLabel(f'{staff["full_name"]} · {staff["staff_code"] or "No CFMS ID"}'))
            layout.addWidget(QLabel(f"Choose games for {meet_level()}."))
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
            show_window(dialog)
        except Exception as exc:
            QMessageBox.critical(self, "Could not edit staff games", str(exc))

class StudentManagementDialog(QDialog):
    """Qt participant management backed by the existing student services and schema."""

    HEADERS = ("PIN", "Participant", "College", "Mobile", "Date of birth", "Branch", "Year", "Sports", "Games", "Approval")

    def refresh_data(self):
        self.refresh_students()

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
        self.student_heading = heading = QLabel("Student Management")
        heading.setObjectName("pageTitle")
        header = WrapRow()
        header.addWidget(heading, 1)
        add_excel_actions(self, header, "Students")
        root.addLayout(header)
        root.setSpacing(12)
        editor = QFrame()
        editor.setObjectName("panel")
        form = QVBoxLayout(editor)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(10)
        self.editor = SlidingEditor(editor, header, "Student form")
        if not getattr(self.parentWidget(), "quick_rosters", False):
            root.addWidget(self.editor)
        self.pin = QLineEdit()
        self.pin.setPlaceholderText("PIN number")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Participant name")
        self.mobile = QLineEdit()
        self.mobile.setPlaceholderText("Mobile number")
        self.dob = QLineEdit()
        self.dob.setPlaceholderText("DD/MM/YYYY")
        self.branch = QLineEdit()
        self.branch.setPlaceholderText("e.g. ECE")
        self.year_of_study = QLineEdit()
        self.year_of_study.setPlaceholderText("e.g. III")
        self.college = Dropdown()
        self.college.addItems(list(self.college_ids))
        self.college.setSizeAdjustPolicy(Dropdown.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.college.setPlaceholderText("Choose a college")
        self.college.setCurrentIndex(-1)
        form.addLayout(registration_fields((
            ("PIN *", self.pin), ("Student name *", self.name),
            ("Mobile", self.mobile), ("Date of birth", self.dob),
            ("Branch / Department", self.branch), ("Year of study", self.year_of_study),
            ("College *", self.college),
        ), widths=(12, 18, 11, 11, 12, 9, 31)))

        entry_actions = QHBoxLayout()
        self.entry_info = QLabel("Select a row to edit the student. Double-click to check eligibility.")
        self.entry_info.setTextFormat(Qt.TextFormat.PlainText)
        self.entry_info.setWordWrap(True)
        self.entry_info.setObjectName("muted")
        self._pin_index = {}
        self.pin.textChanged.connect(self._preview_age)
        self.college.currentIndexChanged.connect(self._preview_age)
        self.dob.textChanged.connect(self._preview_age)
        self._dob_optional = False
        self._saved_dob = ""
        entry_actions.addWidget(self.entry_info, 1)
        reset = QPushButton("Clear Form")
        reset.clicked.connect(self.clear_form)
        entry_actions.addWidget(reset)
        form.addLayout(entry_actions)
        actions = WrapRow()
        self.save_button = QPushButton("Add Student")
        self.save_button.setMinimumWidth(self.save_button.fontMetrics().horizontalAdvance("Update Student") + 42)
        self.save_button.setObjectName("primaryButton")
        self.save_button.clicked.connect(self.save_student)
        entry_actions.addWidget(self.save_button)
        actions.addWidget(QLabel("Roster"))
        for label, handler in (
            ("Approve Selected", self.approve_selected),
            ("Reject Selected", self.reject_selected),
            ("Select All", self.select_all),
            ("Edit Sports / Games", self.edit_events),
            ("Delete Selected", self.delete_selected),
        ):
            button = QPushButton(label)
            if label == "Delete Selected":
                actions.addStretch()
                button.setObjectName("dangerButton")
            button.clicked.connect(handler)
            actions.addWidget(button)
        root.addLayout(actions)

        filters = WrapRow()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search PIN or participant name…")
        self.search.setClearButtonEnabled(True)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(180)
        self.search_timer.timeout.connect(self.refresh_students)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        filters.addWidget(self.search, 2)
        self.college_filter = Dropdown()
        self.college_filter.addItem("All Colleges")
        self.college_filter.addItems(list(self.college_ids))
        self.college_filter.currentIndexChanged.connect(self.refresh_students)
        filters.addWidget(self.college_filter, 2)
        self.level = Dropdown()
        self.level.addItem(meet_level())
        self.level.setEnabled(False)
        self.level.currentIndexChanged.connect(self.refresh_students)
        filters.addWidget(self.level)
        self.approval_filter = Dropdown()
        self.approval_filter.addItems(["All statuses", "Pending", "Approved", "Rejected", "No Event", "DOB issues"])
        self.approval_filter.setAccessibleName("Approval status")
        self.approval_filter.currentIndexChanged.connect(self.refresh_students)
        filters.addWidget(self.approval_filter)
        self.count_label = QLabel("0 participants")
        filters.addWidget(self.count_label)
        root.addLayout(filters)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.cellClicked.connect(self._load_selected_form)
        self.table.cellDoubleClicked.connect(self.show_eligibility)
        if getattr(self.parentWidget(), "quick_rosters", False):
            from ipsgm.ui.quick_roster import QuickRoster
            self.roster = QuickRoster(self)
            root.addWidget(self.roster, 1)
            root.addWidget(self.editor)
        else:
            header = self.table.horizontalHeader()
            for position, name in enumerate(("Sports", "Games", "Approval"), 3):
                header.moveSection(header.visualIndex(self.HEADERS.index(name)), position)
            self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.table.horizontalScrollBar().setStyleSheet(
                "QScrollBar:horizontal { height: 16px; }"
                "QScrollBar::handle:horizontal { background: #6487bc; min-width: 40px; }")
            root.addWidget(self.table, 1)
            self.editor.reveal()

    def refresh_students(self, *_args: Any) -> None:
        try:
            college_id = self.college_ids.get(self.college_filter.currentText())
            with get_connection() as connection:
                self._pin_index = {}
                for person in connection.execute(
                    """SELECT s.id, s.college_id, s.pin_number, c.college_code FROM students s
                       JOIN colleges c ON c.id=s.college_id"""
                ):
                    key = "".join(person["pin_number"].split()).upper()
                    self._pin_index.setdefault(key, []).append(person)
                rows = StudentRepository(connection).list(
                    college_id=college_id, search=self.search.text().strip()
                )
                assignments = connection.execute(
                    """SELECT a.student_id, e.event_name, e.sport_type
                       FROM event_assignments a
                       JOIN events e ON e.id=a.event_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE a.is_active=1 AND e.is_active=1 AND cl.code=?
                       ORDER BY e.event_name""",
                    (self.level.currentText().upper(),),
                ).fetchall()
                preferences = connection.execute(
                    """SELECT p.student_id, p.source_event_name, p.match_status,
                              p.event_id, e.event_name, e.sport_type
                       FROM participant_event_preferences p
                       LEFT JOIN events e ON e.id=p.event_id
                       ORDER BY p.source_event_name"""
                ).fetchall()
            labels: dict[int, dict[str, list[str]]] = {}
            participants_with_events: set[int] = set()
            for row in assignments:
                sid = int(row["student_id"])
                participants_with_events.add(sid)
                bucket = "sports" if str(row["sport_type"]).casefold() == "athletics" else "games"
                target = labels.setdefault(sid, {"sports": [], "games": []})[bucket]
                if row["event_name"] not in target:
                    target.append(row["event_name"])
            for row in preferences:
                sid = int(row["student_id"])
                source = str(row["source_event_name"] or "")
                sport_type = str(row["sport_type"] or "").casefold()
                bucket = ("sports" if sport_type == "athletics" else
                          "games" if sport_type == "games" else
                          "sports" if source.casefold().startswith("sports:") else "games")
                label = str(row["event_name"] or source.split(":", 1)[-1].strip())
                target = labels.setdefault(sid, {"sports": [], "games": []})[bucket]
                if label and label not in target:
                    target.append(label)
                if row["event_id"] is not None and str(row["match_status"] or "").upper() in {"MATCHED", "ASSIGNED"}:
                    participants_with_events.add(sid)
            def displayed_status(row):
                status = str(row["approval_status"] or "PENDING").upper()
                if status == "APPROVED" and int(row["id"]) not in participants_with_events:
                    return "NO EVENT"
                return status
            if self.approval_filter.currentText() == "DOB issues":
                rows = [r for r in rows if student_age_check(r["date_of_birth"], optional=r["dob_optional"])[1]]
            elif self.approval_filter.currentIndex():
                target_status = "NO EVENT" if self.approval_filter.currentText() == "No Event" else self.approval_filter.currentText().upper()
                rows = [row for row in rows if displayed_status(row) == target_status]
            self.table.setUpdatesEnabled(False)
            self.table.clearSelection()
            if hasattr(self, "roster"):
                self.table.setRowCount(0)
            self.table.setRowCount(len(rows))
            for row_index, row in enumerate(rows):
                sid = int(row["id"])
                status = displayed_status(row)
                values = (
                    row["pin_number"], row["participant_name"], row["college_name"],
                    row["mobile"] or "", row["date_of_birth"] or "",
                    row["branch_department"] or "", row["year_of_study"] or "",
                    ", ".join(labels.get(sid, {}).get("sports", [])) or "—",
                    ", ".join(labels.get(sid, {}).get("games", [])) or "—", status,
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if column == 0:
                        item.setData(Qt.ItemDataRole.UserRole, sid)
                    if column == self.HEADERS.index("Approval"):
                        colors = {"APPROVED": ("#dcfce7", "#166534"),
                                  "PENDING": ("#fef3c7", "#92400e"),
                                  "REJECTED": ("#fee2e2", "#991b1b"),
                                  "NO EVENT": ("#e5e7eb", "#374151")}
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
            self.editor.reveal()
            self.selected_student_id = student_id
            self.branch.setText(row["branch_department"] or "")
            self.year_of_study.setText(row["year_of_study"] or "")
            self._dob_optional = bool(row["dob_optional"])
            self._saved_dob = row["date_of_birth"] or ""
            self.pin.setText(str(row["pin_number"]))
            if _column == 0:
                self.pin.setFocus()
                self.pin.selectAll()
            self.college.setEnabled(False)
            self.name.setText(str(row["participant_name"] or ""))
            self.mobile.setText(row["mobile"] or "")
            self.dob.setText(self._saved_dob)
            self._preview_age()
            self.college.setCurrentText(next(
                (label for label, cid in self.college_ids.items() if cid == int(row["college_id"])), ""
            ))
            self.save_button.setText("Update Student")
        except Exception as exc:
            QMessageBox.critical(self, "Student load failed", str(exc))

    def _preview_age(self, *_):
        value = self.dob.text().strip()
        age, issue = student_age_check(value, optional=self._dob_optional)
        if not value:
            text = "DOB optional · Age not checked" if self._dob_optional else "Enter date of birth to check age."
        elif age is None:
            text = "Invalid date · DD/MM/YYYY" if "must use" in issue else issue
        else:
            text = f"Age {age} · " + ("Over the 21-year limit" if issue else "Within age limit")
        pin = "".join(self.pin.text().split()).upper()
        cid = self.college_ids.get(self.college.currentText())
        others = [r for r in self._pin_index.get(pin, ()) if r["id"] != self.selected_student_id]
        if others:
            if any(r["college_id"] == cid for r in others):
                issue = "PIN already registered here. Use Edit Sports / Games to add events."
            else:
                codes = ", ".join(r["college_code"] for r in others)
                issue = f"Verify PIN · Also registered at {codes}"
            text = issue
        self.entry_info.setText(text)
        self.entry_info.setToolTip(issue or "Age today. Approval also checks events and eligibility.")
        self.entry_info.setStyleSheet(
            "color: #d97706; font-weight: 600;" if issue else "color: #13966e; font-weight: 600;"
        )

    def save_student(self, *, notify=True) -> bool:
        try:
            payload = {
                "participant_name": self.name.text().strip(),
                "pin_number": "".join(self.pin.text().split()).upper(),
                "mobile": self.mobile.text().strip(),
                "date_of_birth": self.dob.text().strip(),
                "branch_department": self.branch.text().strip(),
                "year_of_study": self.year_of_study.text().strip(),
            }
            age, issue = student_age_check(payload["date_of_birth"], optional=self._dob_optional)
            if payload["date_of_birth"] and age is None:
                self.dob.setFocus()
                raise ValueError(issue)
            with get_connection() as connection:
                service = StudentService(connection)
                cid = self.college_ids.get(self.college.currentText())
                if any(r["id"] != self.selected_student_id and r["college_id"] == cid
                       for r in self._pin_index.get(payload["pin_number"], ())):
                    raise ValueError("PIN already registered here. Use Edit Sports / Games to add events.")
                if self.selected_student_id is None:
                    college_id = self.college_ids.get(self.college.currentText())
                    if college_id is None:
                        raise ValueError("Select a college before adding a student.")
                    payload["college_id"] = college_id
                    payload["gender"] = "Male"
                    service.create_student(payload)
                    message = "Student record created."
                else:
                    reset_approval = (issue and payload["date_of_birth"] != self._saved_dob
                                      and service.students.get(self.selected_student_id)["approval_status"] == "APPROVED")
                    if reset_approval and QMessageBox.question(
                        self, "Review approval", f"{issue}\nSave this change and return the student to Pending?",
                        QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel
                    ) != QMessageBox.Yes:
                        return False
                    service.update_student(self.selected_student_id, payload)
                    if reset_approval:
                        service.students.set_approval_status(self.selected_student_id, "PENDING")
                    message = "Student record updated."
            if notify:
                QMessageBox.information(self, "Student saved", message)
            self.clear_form()
            self.refresh_students()
            return True
        except ValueError as exc:
            QMessageBox.warning(self, "Validation error", str(exc))
        except Exception as exc:
            QMessageBox.critical(self, "Student save failed", str(exc))
        return False

    def clear_form(self) -> None:
        self.selected_student_id = None
        self._dob_optional = False
        self._saved_dob = ""
        self.pin.setEnabled(True)
        self.college.setEnabled(True)
        for field in (self.pin, self.name):
            field.clear()
        self.mobile.clear()
        self.dob.clear()
        self.entry_info.setStyleSheet("")
        self.entry_info.setToolTip("")
        self.entry_info.setText("Select a row to edit the student. Double-click to check eligibility.")
        self.branch.clear()
        self.year_of_study.clear()
        self.save_button.setText("Add Student")
        self.table.clearSelection()

    def select_all(self) -> None:
        self.table.selectAll()

    def approve_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            QMessageBox.warning(self, "Select students", "Select one or more students first.")
            return
        if self.selected_student_id in ids and self.dob.text().strip() != self._saved_dob:
            _, issue = student_age_check(self.dob.text(), optional=self._dob_optional)
            if issue:
                QMessageBox.warning(self, "Check date of birth", issue)
                self.dob.setFocus()
                return
            if QMessageBox.question(
                self, "Unsaved date of birth",
                "Save all edits to this student before checking the selected students for approval?",
                QMessageBox.Save | QMessageBox.Cancel, QMessageBox.Cancel
            ) != QMessageBox.Save or not self.save_student(notify=False):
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
                saved = StudentRepository(connection).get(student_id)
                age, issue = student_age_check(saved["date_of_birth"], optional=saved["dob_optional"])
                result = StudentService(connection).evaluate_eligibility(
                    student_id, self.level.currentText()
                )
            status = result.get("status", "UNKNOWN")
            details = result.get("errors", []) + result.get("reviews", [])
            if issue:
                status = "APPROVAL BLOCKED"
                details.insert(0, issue)
            else:
                age_note = "DOB not provided · Age not checked" if age is None else f"Age {age} · Within age limit"
                details = [age_note] + (details or result.get("passed", []))
            QMessageBox.information(
                self, f"{self.level.currentText()} eligibility · {status} (saved record)",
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
                pending_preferences = connection.execute(
                    """SELECT source_event_name FROM participant_event_preferences
                       WHERE student_id=? AND (match_status='UNMATCHED' OR event_id IS NULL)
                       ORDER BY id""", (student_id,)
                ).fetchall()
                assignments = connection.execute(
                    "SELECT DISTINCT event_id FROM event_assignments WHERE student_id=? AND is_active=1 "
                    "AND competition_level_id=(SELECT id FROM competition_levels WHERE code=?)",
                    (student_id, self.level.currentText().upper()),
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
                QMessageBox.information(self, "No events", "No active events are configured for students.")
                return
            dialog = QDialog(self)
            dialog.setWindowTitle(f'Sports / Games · {student["participant_name"]}')
            dialog.resize(540, 650)
            layout = QVBoxLayout(dialog)
            layout.addWidget(QLabel(f'{student["participant_name"]} · {student["pin_number"]}'))
            if pending_preferences:
                pending_heading = QLabel("Imported event choices awaiting review")
                pending_heading.setObjectName("sectionTitle")
                layout.addWidget(pending_heading)
                for pending in pending_preferences:
                    pending_label = QLabel(
                        f" PENDING · {pending['source_event_name']} — "
                        f"No exact active official event matched this imported choice. "
                        "Select the correct official event below."
                    )
                    pending_label.setWordWrap(True)
                    pending_label.setObjectName("warning")
                    layout.addWidget(pending_label)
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
                            "SELECT id, event_id FROM event_assignments WHERE student_id=? AND is_active=1 "
                            "AND competition_level_id=(SELECT id FROM competition_levels WHERE code=?)",
                            (student_id, self.level.currentText().upper()),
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
            show_window(dialog)
        except Exception as exc:
            QMessageBox.critical(self, "Could not edit events", str(exc))

def create_application() -> QApplication:
    app = QApplication.instance() or QApplication([])
    from ipsgm.ui.qt_refresh import install_refresh
    install_refresh(app)
    app.setApplicationName("IPSGM Management")
    app.setOrganizationName("IPSGM")
    apply_theme()
    return app
