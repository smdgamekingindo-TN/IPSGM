"""PySide6 room inventory and college accommodation allocation workspace."""
from __future__ import annotations

from typing import Any

from openpyxl import Workbook
from ipsgm.ui.qt_refresh import refresh_button
from ipsgm.app_settings import meet_level
from ipsgm.ui.qt_responsive import add_workspace_table, WrapRow, fit_dialog
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.ui.qt_excel import add_excel_actions
from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.room_allocation_service import (
    RoomAllocationService, ensure_default_host_college,
)


class QtRoomAllocationDialog(QDialog):
    """Room inventory, automatic/manual allocation, and college-first overview."""

    ROOM_HEADERS = ("Room", "Host College", "Room Type", "Capacity", "Allocated", "Allocation Records")
    ALLOCATION_HEADERS = ("Room", "Type", "Host College", "Participant College", "Level", "Allocated", "Capacity")

    def refresh_data(self):
        self.refresh()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Room Allocation · IPSGM")
        self.resize(1480, 920)
        self.setMinimumSize(1050, 700)
        with get_connection() as connection:
            self.host_college_id = ensure_default_host_college(connection)
        self.colleges = [
            row for row in CollegeService().list_colleges()
            if int(row["id"]) != self.host_college_id
        ]
        self.college_ids = {
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in self.colleges
        }
        self._build()
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        title = QLabel("Room Allocation & Inventory")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        root.addWidget(QLabel("Host institution: Andhra Polytechnic, Kakinada"))

        inventory_form = QFormLayout()
        self.room_number = QLineEdit()
        self.room_number.setPlaceholderText("e.g. A-101")
        self.capacity = QSpinBox()
        self.capacity.setRange(1, 100000)
        self.capacity.setValue(30)
        self.room_type = Dropdown()
        self.room_type.addItem("Mixed", "MIXED")
        self.room_type.addItem("Students only", "STUDENT")
        self.room_type.addItem("Staff only", "STAFF")
        inventory_form.addRow("Room number", self.room_number)
        inventory_form.addRow("Total participant capacity", self.capacity)
        inventory_form.addRow("Room type", self.room_type)
        root.addLayout(inventory_form)
        inventory_actions = WrapRow()
        add_room = QPushButton("Add Room")
        add_room.clicked.connect(self.add_room)
        inventory_actions.addWidget(add_room)
        edit_room = QPushButton("Edit Selected Room")
        edit_room.clicked.connect(self.edit_room)
        inventory_actions.addWidget(edit_room)
        inventory_actions.addStretch(1)
        add_excel_actions(self, inventory_actions, "Rooms")
        inventory_actions.addWidget(refresh_button(self))
        root.addLayout(inventory_actions)

        root.addWidget(QLabel("Registered Rooms"))
        self.room_table = QTableWidget(0, len(self.ROOM_HEADERS))
        self.room_table.setHorizontalHeaderLabels(self.ROOM_HEADERS)
        self._configure_table(self.room_table)
        self.room_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        add_workspace_table(self, root, self.room_table, 2)

        controls = WrapRow()
        self.college_filter = Dropdown()
        self.college_filter.addItem("All Colleges")
        self.college_filter.addItems(list(self.college_ids))
        controls.addWidget(QLabel("Participating college"))
        controls.addWidget(self.college_filter, 2)
        self.level_filter = Dropdown()
        self.level_filter.addItem(meet_level())
        self.level_filter.setEnabled(False)
        controls.addWidget(QLabel("Competition"))
        controls.addWidget(self.level_filter)
        self.mode_filter = Dropdown()
        self.mode_filter.addItem("Mixed rooms", "MIXED")
        self.mode_filter.addItem("Separate student / staff rooms", "SEPARATE")
        controls.addWidget(QLabel("Allocation mode"))
        controls.addWidget(self.mode_filter, 2)
        root.addLayout(controls)

        allocation_actions = WrapRow()
        allocate = QPushButton("Allocate Automatically")
        allocate.setObjectName("primaryButton")
        allocate.clicked.connect(self.allocate)
        allocation_actions.addWidget(allocate)
        reallocate = QPushButton("Reallocate")
        reallocate.clicked.connect(self.reallocate)
        allocation_actions.addWidget(reallocate)
        manual = QPushButton("Manual Room Allocation")
        manual.clicked.connect(self.manual_allocate)
        allocation_actions.addWidget(manual)
        overview = QPushButton("College Allocation Overview")
        overview.clicked.connect(self.open_overview)
        allocation_actions.addWidget(overview)
        export = QPushButton("Export Allocations")
        export.clicked.connect(self.export_allocations)
        allocation_actions.addWidget(export)
        allocation_actions.addStretch(1)
        root.addLayout(allocation_actions)

        root.addWidget(QLabel("College Room Assignments"))
        self.allocation_table = QTableWidget(0, len(self.ALLOCATION_HEADERS))
        self.allocation_table.setHorizontalHeaderLabels(self.ALLOCATION_HEADERS)
        self._configure_table(self.allocation_table)
        add_workspace_table(self, root, self.allocation_table, 2)

    @staticmethod
    def _configure_table(table: QTableWidget) -> None:
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)

    def refresh(self, *_args) -> None:
        try:
            with get_connection() as connection:
                service = RoomAllocationService(connection)
                rooms = [dict(row) for row in service.list_rooms(competition_level=self.level_filter.currentText())]
                allocations = [dict(row) for row in service.list_allocations(
                    competition_level=self.level_filter.currentText()
                )]
            self.room_table.setRowCount(0)
            for room in rooms:
                values = (
                    room["room_number"], room["host_college"], room.get("room_type", "MIXED"),
                    room["student_capacity"], room["allocated_students"], room["allocation_count"],
                )
                self._append_row(self.room_table, values, int(room["id"]))
            self.allocation_table.setRowCount(0)
            for row in allocations:
                values = (
                    row["room_number"], row["room_type"], row["host_college"],
                    row["participant_college"], row["competition_level"],
                    row["allocated_students"], row["student_capacity"],
                )
                self._append_row(self.allocation_table, values, int(row["id"]))
        except Exception as exc:
            QMessageBox.critical(self, "Room refresh failed", str(exc))

    @staticmethod
    def _append_row(table: QTableWidget, values: tuple[Any, ...], identity: int) -> None:
        row = table.rowCount()
        table.insertRow(row)
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value if value is not None else ""))
            if column in (3, 4, 5, 6):
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if column == 0:
                item.setData(Qt.ItemDataRole.UserRole, identity)
            table.setItem(row, column, item)

    def add_room(self) -> None:
        try:
            with get_connection() as connection:
                RoomAllocationService(connection).create_room(
                    host_college_id=self.host_college_id,
                    room_number=self.room_number.text(),
                    student_capacity=self.capacity.value(),
                    room_type=str(self.room_type.currentData()),
                )
            self.room_number.clear()
            self.refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Room creation failed", str(exc))

    def edit_room(self) -> None:
        selected = self.room_table.selectionModel().selectedRows()
        if not selected:
            QMessageBox.warning(self, "Select a room", "Select a registered room first.")
            return
        row_index = selected[0].row()
        room_id = int(self.room_table.item(row_index, 0).data(Qt.ItemDataRole.UserRole))
        current_number = self.room_table.item(row_index, 0).text()
        current_capacity = int(self.room_table.item(row_index, 3).text())
        number, ok = QInputDialog.getText(self, "Edit room", "Room number:", text=current_number)
        if not ok:
            return
        capacity, ok = QInputDialog.getInt(
            self, "Edit room", "Total participant capacity:",
            current_capacity, 1, 100000,
        )
        if not ok:
            return
        try:
            with get_connection() as connection:
                service = RoomAllocationService(connection)
                affected = connection.execute(
                    """SELECT a.participant_college_id, cl.code AS level_code,
                              GROUP_CONCAT(DISTINCT r.room_type) AS room_types
                       FROM room_allocations a
                       JOIN accommodation_rooms r ON r.id=a.room_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE a.room_id=?
                       GROUP BY a.participant_college_id, cl.code""",
                    (room_id,),
                ).fetchall()
                if affected:
                    answer = QMessageBox.question(
                        self, "Rebuild affected allocations?",
                        "This room is assigned. Saving will replace affected college allocations "
                        "for the relevant competition levels. Continue?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                        QMessageBox.StandardButton.Cancel,
                    )
                    if answer != QMessageBox.StandardButton.Yes:
                        return
                service.update_room(
                    room_id, room_number=number, student_capacity=capacity,
                    allow_reallocation=bool(affected),
                )
                for entry in affected:
                    kinds = {v.strip().upper() for v in str(entry["room_types"] or "MIXED").split(",")}
                    service.reallocate_college(
                        host_college_id=self.host_college_id,
                        participant_college_id=int(entry["participant_college_id"]),
                        competition_level=str(entry["level_code"]),
                        allocation_mode="SEPARATE" if kinds & {"STUDENT", "STAFF"} else "MIXED",
                    )
            self.refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Room update failed", str(exc))

    def _selected_colleges(self) -> list[tuple[str, int]]:
        selected = self.college_filter.currentText()
        if selected == "All Colleges":
            return [(str(row["name"]), int(row["id"])) for row in self.colleges]
        college_id = self.college_ids.get(selected)
        return [(selected, college_id)] if college_id is not None else []

    def allocate(self) -> None:
        targets = self._selected_colleges()
        if not targets:
            QMessageBox.warning(self, "Select a college", "Choose a participating college.")
            return
        try:
            with get_connection() as connection:
                service = RoomAllocationService(connection)
                outcomes = [
                    (name, service.allocate_college(
                        host_college_id=self.host_college_id,
                        participant_college_id=college_id,
                        competition_level=self.level_filter.currentText(),
                        allocation_mode=str(self.mode_filter.currentData()),
                    ))
                    for name, college_id in targets
                ]
            self.refresh()
            lines = [
                f'{name}: {outcome["total_allocated_students"]}/{outcome["required_participants"]} allocated; '
                f'{outcome["remaining_students"] + outcome["remaining_staff"]} remaining'
                for name, outcome in outcomes
            ]
            QMessageBox.information(self, "Allocation result", "\n".join(lines[:40]))
        except Exception as exc:
            QMessageBox.critical(self, "Room allocation failed", str(exc))

    def reallocate(self) -> None:
        targets = self._selected_colleges()
        if not targets:
            QMessageBox.warning(self, "Select a college", "Choose a participating college.")
            return
        answer = QMessageBox.question(
            self, "Confirm reallocation",
            f"Replace existing {self.level_filter.currentText()} allocations for "
            f"{'all selected colleges' if len(targets) > 1 else targets[0][0]}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                service = RoomAllocationService(connection)
                outcomes = [
                    (name, service.reallocate_college(
                        host_college_id=self.host_college_id,
                        participant_college_id=college_id,
                        competition_level=self.level_filter.currentText(),
                        allocation_mode=str(self.mode_filter.currentData()),
                    ))
                    for name, college_id in targets
                ]
            self.refresh()
            QMessageBox.information(
                self, "Reallocation complete",
                "\n".join(f'{name}: {outcome["total_allocated_students"]}/{outcome["required_participants"]}'
                          for name, outcome in outcomes[:40]),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Reallocation failed", str(exc))

    def manual_allocate(self) -> None:
        targets = self._selected_colleges()
        if len(targets) != 1:
            QMessageBox.warning(self, "Select one college", "Manual allocation requires one participating college.")
            return
        try:
            with get_connection() as connection:
                people_count = int(connection.execute(
                    "SELECT (SELECT COUNT(*) FROM students WHERE college_id=? AND is_active=1) + "
                    "(SELECT COUNT(*) FROM staff_members WHERE college_id=? AND is_active=1)",
                    (targets[0][1], targets[0][1]),
                ).fetchone()[0])
                rooms = [dict(row) for row in RoomAllocationService(connection).list_rooms(competition_level=self.level_filter.currentText())]
            if people_count <= 0:
                QMessageBox.warning(
                    self, "No participants",
                    "This college has no active students or staff. Import participant data before allocating a room.",
                )
                return
            if not rooms:
                QMessageBox.warning(self, "No rooms", "Add room inventory before allocating participants.")
                return
            dialog = QDialog(self)
            dialog.setWindowTitle("Manual room allocation")
            form = QFormLayout(dialog)
            picker = Dropdown()
            picker.setAccessibleName("Room")
            participants = QSpinBox()
            participants.setRange(1, 100000)
            note = QLineEdit()
            note.setPlaceholderText("Optional")
            form.addRow("Room", picker)
            form.addRow("Participants", participants)
            form.addRow("Note", note)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                       QDialogButtonBox.StandardButton.Cancel)
            buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Assign room")

            def populate_rooms(available):
                selected = picker.currentData()
                picker.clear()
                for room in available:
                    picker.addItem(
                        f'{room["room_number"]} · {room["room_type"]} · {room["host_college"]} '
                        f'· capacity {room["student_capacity"]} · used {room["allocated_students"]}',
                        int(room["id"]),
                    )
                if selected is not None:
                    picker.setCurrentIndex(picker.findData(selected))
                buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(picker.currentIndex() >= 0)

            def reload_rooms():
                with get_connection() as connection:
                    available = RoomAllocationService(connection).list_rooms(
                        competition_level=self.level_filter.currentText())
                    populate_rooms(available)

            populate_rooms(rooms)
            picker.currentIndexChanged.connect(
                lambda index: buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(index >= 0))
            buttons.addButton(refresh_button(dialog, reload_rooms), QDialogButtonBox.ButtonRole.ActionRole)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            form.addRow(buttons)
            fit_dialog(dialog)
            accepted = dialog.exec()
            room_id = picker.currentData()
            choice, amount, notes = picker.currentText(), participants.value(), note.text()
            dialog.deleteLater()
            if not accepted:
                return
            with get_connection() as connection:
                RoomAllocationService(connection).allocate_room(
                    room_id=room_id, participant_college_id=targets[0][1],
                    competition_level=self.level_filter.currentText(),
                    allocated_students=amount, notes=notes.strip() or "Manual allocation",
                )
            self.refresh()
            QMessageBox.information(self, "Room assigned", f"{amount} participants assigned to {choice}.")
        except Exception as exc:
            QMessageBox.critical(self, "Manual allocation failed", str(exc))

    def export_allocations(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export room allocations", "IPSGM_Room_Allocations.xlsx",
            "Excel workbook (*.xlsx)",
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            with get_connection() as connection:
                rows = [dict(row) for row in RoomAllocationService(connection).list_allocations(
                    competition_level=self.level_filter.currentText())]
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Room Allocations"
            sheet.append(["Room", "Room Type", "Host College", "Participant College",
                          "College Code", "Competition Level", "Allocated People",
                          "Room Capacity", "Stay Days", "Notes"])
            for row in rows:
                sheet.append([
                    row["room_number"], row["room_type"], row["host_college"],
                    row["participant_college"], row["college_code"], row["competition_level"],
                    row["allocated_students"], row["student_capacity"], row["stay_days"], row["notes"],
                ])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for cells in sheet.columns:
                letter = cells[0].column_letter
                sheet.column_dimensions[letter].width = min(
                    42, max(12, max(len(str(cell.value or "")) for cell in cells) + 2)
                )
            workbook.save(path)
            QMessageBox.information(self, "Export complete", f"Exported {len(rows)} allocation records.")
        except Exception as exc:
            QMessageBox.critical(self, "Export failed", str(exc))

    def open_overview(self) -> None:
        dialog = QtCollegeRoomOverviewDialog(self)
        dialog.setModal(False)
        fit_dialog(dialog)
        dialog.show()
        if not hasattr(self, "_overview_dialogs"):
            self._overview_dialogs = []
        self._overview_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self._overview_dialogs.remove(d)
            if d in self._overview_dialogs else None
        )


class QtCollegeRoomOverviewDialog(QDialog):
    """College-level occupancy summary with combined student/staff drill-down."""

    HEADERS = ("Code", "College", "Students", "Staff", "Total People", "Allocated", "Not Allocated", "Assigned Rooms")

    def refresh_data(self):
        self.refresh()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("College Room Allocation Overview")
        self.resize(1280, 760)
        layout = QVBoxLayout(self)
        title = QLabel("College-wise Room Allocation")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        toolbar = WrapRow()
        self.level = Dropdown()
        self.level.addItem(meet_level())
        self.level.setEnabled(False)
        self.level.currentIndexChanged.connect(self.refresh)
        toolbar.addWidget(QLabel("Competition"))
        toolbar.addWidget(self.level)
        refresh = refresh_button(self)
        toolbar.addWidget(refresh)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)
        layout.addWidget(QLabel("Double-click a college to inspect its combined student and staff roster."))
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        QtRoomAllocationDialog._configure_table(self.table)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.cellDoubleClicked.connect(self.show_college_people)
        add_workspace_table(self, layout, self.table, 1)
        self.refresh()

    def refresh(self, *_args) -> None:
        try:
            level = self.level.currentText().upper()
            with get_connection() as connection:
                rows = connection.execute(
                    """SELECT c.id, c.college_code, c.name,
                              (SELECT COUNT(*) FROM students s
                               WHERE s.college_id=c.id AND s.is_active=1) AS students,
                              (SELECT COUNT(*) FROM staff_members f
                               WHERE f.college_id=c.id AND f.is_active=1) AS staff,
                              COALESCE((SELECT SUM(a.allocated_beds)
                                FROM room_allocations a
                                JOIN competition_levels cl ON cl.id=a.competition_level_id
                                WHERE a.participant_college_id=c.id AND cl.code=?),0) AS allocated,
                              COALESCE((SELECT GROUP_CONCAT(r.room_number, ', ')
                                FROM (SELECT DISTINCT a.room_id FROM room_allocations a
                                      JOIN competition_levels cl ON cl.id=a.competition_level_id
                                      WHERE a.participant_college_id=c.id AND cl.code=?) assigned
                                JOIN accommodation_rooms r ON r.id=assigned.room_id),'Not allocated') AS rooms
                       FROM colleges c
                       WHERE c.is_active=1 AND upper(c.college_code)<>'HOST-AP-KKD'
                       ORDER BY c.college_code""",
                    (level, level),
                ).fetchall()
            self.table.setRowCount(0)
            for college in rows:
                students, staff = int(college["students"]), int(college["staff"])
                required, allocated = students + staff, int(college["allocated"])
                values = (
                    college["college_code"], college["name"], students, staff, required,
                    allocated, max(0, required - allocated), college["rooms"],
                )
                QtRoomAllocationDialog._append_row(self.table, values, int(college["id"]))
        except Exception as exc:
            QMessageBox.critical(self, "Overview refresh failed", str(exc))

    def show_college_people(self, row: int, _column: int) -> None:
        college_id = int(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
        college_name = self.table.item(row, 1).text()
        level = self.level.currentText().upper()
        try:
            detail = QDialog(self)
            detail.setWindowTitle(f"College Participants & Rooms · {college_name}")
            detail.resize(1100, 720)
            root = QVBoxLayout(detail)
            heading = QLabel(f"{college_name} · Combined student and staff roster")
            heading.setObjectName("sectionTitle")
            root.addWidget(heading)
            roster = QTableWidget(0, 4)
            roster.setHorizontalHeaderLabels(("Type", "PIN / Staff ID", "Name", "Approval"))
            QtRoomAllocationDialog._configure_table(roster)
            counts = QLabel()
            root.addWidget(counts)
            add_workspace_table(detail, root, roster, 2)
            root.addWidget(QLabel(f"{level.title()} room assignments"))
            room_table = QTableWidget(0, 6)
            room_table.setHorizontalHeaderLabels(("Room", "Type", "Allocated People", "Capacity", "Stay Days", "Notes"))
            QtRoomAllocationDialog._configure_table(room_table)
            add_workspace_table(detail, root, room_table, 1)

            def reload_detail():
                with get_connection() as connection:
                    students = connection.execute(
                        """SELECT pin_number AS person_code, participant_name AS person_name,
                                  approval_status
                           FROM students WHERE college_id=? AND is_active=1
                           ORDER BY participant_name COLLATE NOCASE""",
                        (college_id,),
                    ).fetchall()
                    staff = connection.execute(
                        """SELECT COALESCE(staff_code,'STAFF-'||id) AS person_code,
                                  full_name AS person_name, approval_status
                           FROM staff_members WHERE college_id=? AND is_active=1
                           ORDER BY full_name COLLATE NOCASE""",
                        (college_id,),
                    ).fetchall()
                    rooms = connection.execute(
                        """SELECT r.room_number, r.room_type, a.allocated_beds, r.capacity,
                                  a.stay_days, a.notes
                           FROM room_allocations a
                           JOIN accommodation_rooms r ON r.id=a.room_id
                           JOIN competition_levels cl ON cl.id=a.competition_level_id
                           WHERE a.participant_college_id=? AND cl.code=?
                           ORDER BY r.room_number""",
                        (college_id, level),
                    ).fetchall()
                roster.setRowCount(0)
                room_table.setRowCount(0)
                counts.setText(f"Students: {len(students)} · Staff: {len(staff)}")
                for kind, records in (("Student", students), ("Staff", staff)):
                    for person in records:
                        values = (kind, person["person_code"], person["person_name"],
                                  person["approval_status"] or "PENDING")
                        QtRoomAllocationDialog._append_row(roster, values, len(values) + roster.rowCount())
                for room in rooms:
                    QtRoomAllocationDialog._append_row(
                        room_table,
                        (room["room_number"], room["room_type"], room["allocated_beds"],
                         room["capacity"], room["stay_days"], room["notes"] or ""),
                        room_table.rowCount() + 1,
                    )

            root.addWidget(refresh_button(detail, reload_detail))
            reload_detail()
            fit_dialog(detail)
            detail.exec()
        except Exception as exc:
            QMessageBox.critical(self, "College details failed", str(exc))
