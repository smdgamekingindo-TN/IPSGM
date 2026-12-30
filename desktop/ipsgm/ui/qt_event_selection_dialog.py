"""PySide6 workspace to view participants selected for a college and event."""
from __future__ import annotations

from typing import Any

from ipsgm.app_settings import meet_level
from ipsgm.ui.qt_responsive import add_workspace_table, WrapRow
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.event_service import EventService
from ipsgm.services.staff_service import StaffService
from ipsgm.ui.qt_dropdown import Dropdown


class QtEventSelectionDialog(QDialog):
    """Display students or staff matching the selected college and event."""

    HEADERS = ("Chest No.", "PIN", "Student Name", "Approval")

    def refresh_data(self):
        self.reload_options()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Event Selection · IPSGM")
        self.resize(1260, 760)
        self.setMinimumSize(900, 560)
        self.events: list[dict[str, Any]] = []
        self.staff_events: list[dict[str, Any]] = []
        self._build()
        self.reload_options()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        title = QLabel("Event Selection")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        instructions = QLabel("Choose a college, participant type and event to see the roster.")
        instructions.setWordWrap(True)
        root.addWidget(instructions)

        filters = WrapRow()
        self.college = Dropdown()
        self.participant_type = Dropdown()
        self.participant_type.addItems(["Students", "Staff"])
        self.event_type = Dropdown()
        self.event_type.addItems(["Sports", "Games"])
        self.event_combo = Dropdown()

        for label, widget, stretch in (
            ("College", self.college, 2),
            ("Participant Type", self.participant_type, 1),
        ):
            column = QVBoxLayout()
            column.addWidget(QLabel(label))
            column.addWidget(widget)
            filters.addLayout(column, stretch)

        self.event_type_wrap = QWidget()
        event_type_column = QVBoxLayout(self.event_type_wrap)
        event_type_column.setContentsMargins(0, 0, 0, 0)
        event_type_column.addWidget(QLabel("Event Type"))
        event_type_column.addWidget(self.event_type)
        filters.addWidget(self.event_type_wrap, 1)

        event_column = QVBoxLayout()
        event_column.addWidget(QLabel("Event"))
        event_column.addWidget(self.event_combo)
        filters.addLayout(event_column, 2)

        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.reload_options)
        filters.addWidget(refresh)
        root.addLayout(filters)

        self.summary = QLabel("—")
        # The label starts with a single dash and can grow after any filter change.
        self.summary.setWordWrap(True)
        self.summary.setObjectName("muted")
        root.addWidget(self.summary)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        add_workspace_table(self, root, self.table, 1)

        self.college.currentIndexChanged.connect(self.refresh_participants)
        self.participant_type.currentIndexChanged.connect(self._on_participant_type_changed)
        self.event_type.currentIndexChanged.connect(self._populate_events)
        self.event_combo.currentIndexChanged.connect(self.refresh_participants)

    def reload_options(self) -> None:
        selected_college = self.college.currentData()
        selected_event = self.event_combo.currentData()
        colleges = CollegeService().list_colleges()
        with get_connection() as connection:
            self.events = [dict(row) for row in EventService(connection).list_events()
                                   if row["gender_category"] != "Female"]
            self.staff_events = [dict(row) for row in StaffService(connection).list_staff_events()]

        self.college.blockSignals(True)
        self.college.clear()
        self.college.addItem("All Colleges", None)
        for row in colleges:
            self.college.addItem(f'{row["college_code"]} · {row["name"]}', int(row["id"]))
        college_index = self.college.findData(selected_college)
        self.college.setCurrentIndex(college_index if college_index >= 0 else 0)
        self.college.blockSignals(False)

        self._on_participant_type_changed(selected_event_id=selected_event)

    def _on_participant_type_changed(self, *_args: Any, selected_event_id: int | None = None) -> None:
        is_staff = self.participant_type.currentText() == "Staff"
        self.event_type_wrap.setVisible(not is_staff)
        self._populate_events(selected_event_id=selected_event_id)

    def _populate_events(self, *_args: Any, selected_event_id: int | None = None) -> None:
        is_staff = self.participant_type.currentText() == "Staff"
        if is_staff:
            matching = self.staff_events
        else:
            wanted = "athletics" if self.event_type.currentText() == "Sports" else "games"
            matching = [row for row in self.events if str(row.get("sport_type", "")).casefold() == wanted]
        self.event_combo.blockSignals(True)
        self.event_combo.clear()
        self.event_combo.addItem("All", None)
        for row in matching:
            gender = row.get("gender_category") or ""
            label = f'{row["event_name"]} · {gender}' if is_staff and gender else str(row["event_name"])
            self.event_combo.addItem(label, int(row["id"]))
        if selected_event_id is not None:
            event_index = self.event_combo.findData(selected_event_id)
            if event_index >= 0:
                self.event_combo.setCurrentIndex(event_index)
        self.event_combo.blockSignals(False)
        self.refresh_participants()

    def refresh_participants(self, *_args: Any) -> None:
        is_staff = self.participant_type.currentText() == "Staff"
        is_sports = (not is_staff) and (self.event_type.currentText() == "Sports")
        self.table.setColumnCount(5 if is_staff else 4)
        self.table.setHorizontalHeaderLabels(
            ("Chest No.", "CFMS ID", "Staff Name", "Gender", "Approval")
            if is_staff
            else self.HEADERS
        )
        self.table.setColumnHidden(0, not is_sports)
        if hasattr(self.table, "quick_view"):
            self.table.quick_view.sync_columns()

        event_id = self.event_combo.currentData()
        if self.event_combo.count() <= 1:
            self.table.setRowCount(0)
            self.summary.setText("No events available for the selected inputs.")
            return
        college_id = self.college.currentData()

        if is_staff:
            params: list[object] = []
            event_clause = ""
            if event_id is not None:
                event_clause = " AND a.staff_event_id = ?"
                params.append(int(event_id))
            college_clause = ""
            if college_id is not None:
                college_clause = " AND s.college_id = ?"
                params.append(int(college_id))
            with get_connection() as connection:
                staff_rows = connection.execute(
                    f"""SELECT DISTINCT s.id AS staff_id, s.staff_code, s.full_name,
                               s.gender, s.approval_status, c.college_code
                        FROM staff_event_assignments a
                        JOIN staff_members s ON s.id = a.staff_id
                        JOIN colleges c ON c.id = s.college_id
                        WHERE a.competition_level_id=(SELECT id FROM competition_levels WHERE code=?)
                          AND s.is_active = 1{event_clause}{college_clause}
                        ORDER BY c.college_code, s.full_name COLLATE NOCASE""",
                    [meet_level().upper(), *params],
                ).fetchall()
            rows = [
                (
                    "—",
                    str(row["staff_code"]),
                    str(row["full_name"]),
                    str(row["gender"] or "—"),
                    str(row["approval_status"] or "PENDING").upper(),
                )
                for row in staff_rows
            ]
        else:
            sport_type = "athletics" if is_sports else "games"
            params = [sport_type]
            event_clause = ""
            if event_id is not None:
                event_clause = " AND e.id = ?"
                params.append(int(event_id))
            college_clause = ""
            if college_id is not None:
                college_clause = " AND s.college_id = ?"
                params.append(int(college_id))
            with get_connection() as connection:
                assigned_rows = connection.execute(
                    f"""SELECT s.id AS student_id, s.chest_number, s.pin_number, s.participant_name,
                               s.approval_status
                        FROM event_assignments a
                        JOIN students s ON s.id = a.student_id
                        JOIN colleges c ON c.id = s.college_id
                        JOIN events e ON e.id = a.event_id
                        WHERE a.competition_level_id=(SELECT id FROM competition_levels WHERE code=?)
                          AND a.is_active = 1 AND s.is_active = 1
                          AND lower(e.sport_type) = ?{event_clause}{college_clause}
                        ORDER BY c.college_code, s.participant_name COLLATE NOCASE""",
                    [meet_level().upper(), *params],
                ).fetchall()
                preferred_rows = connection.execute(
                    f"""SELECT s.id AS student_id, s.chest_number, s.pin_number, s.participant_name,
                               s.approval_status
                        FROM participant_event_preferences p
                        JOIN students s ON s.id = p.student_id
                        JOIN colleges c ON c.id = s.college_id
                        JOIN events e ON e.id = p.event_id
                        WHERE s.is_active = 1
                          AND lower(e.sport_type) = ?{event_clause}{college_clause}
                        ORDER BY c.college_code, s.participant_name COLLATE NOCASE""",
                    params,
                ).fetchall()
            by_student: dict[int, tuple[str, ...]] = {}
            for row in (*assigned_rows, *preferred_rows):
                sid = int(row["student_id"])
                if sid in by_student:
                    continue
                by_student[sid] = (
                    str(row["chest_number"] or "—"),
                    str(row["pin_number"]),
                    str(row["participant_name"]),
                    str(row["approval_status"] or "PENDING").upper(),
                )
            rows = list(by_student.values())

        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(rows))
        for row_index, values in enumerate(rows):
            for col_index, value in enumerate(values):
                self.table.setItem(row_index, col_index, QTableWidgetItem(value))
        self.table.setUpdatesEnabled(True)

        count = len(rows)
        if is_staff:
            noun = "staff member" if count == 1 else "staff members"
            context = f"{self.college.currentText()} · Staff · {self.event_combo.currentText()}"
        else:
            noun = "student" if count == 1 else "students"
            context = f"{self.college.currentText()} · Students · {self.event_type.currentText()} · {self.event_combo.currentText()}"
        self.summary.setText(
            f"{count} {noun} found for {context}."
            if count
            else "No participants found for the selected inputs."
        )
