"""Student chest numbers, with one row per athlete and local filtering."""
from collections import Counter

from openpyxl import Workbook
from ipsgm.ui.qt_refresh import refresh_button
from ipsgm.app_settings import meet_level
from ipsgm.ui.qt_responsive import add_workspace_table, WrapRow
from PySide6.QtCore import QAbstractTableModel, QItemSelection, QItemSelectionModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QDialog, QFileDialog, QHeaderView,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTableView, QVBoxLayout,
)

from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.database.connection import get_connection
from ipsgm.services.chest_roster import athletics_roster
from ipsgm.services.participant_assignment_service import ParticipantAssignmentService


READY = "Ready"
COLORS = {
    READY: ("#DBEAFE", "#1E40AF"),
    "Allocated": ("#DCFCE7", "#166534"),
    "Payment due": ("#FEF3C7", "#854D0E"),
    "Awaiting approval": ("#EDE9FE", "#5B21B6"),
    "Rejected": ("#FEE2E2", "#991B1B"),
}


def allocation_status(row):
    if row["approval_status"] == "REJECTED":
        return "Rejected"
    if row["approval_status"] != "APPROVED":
        return "Awaiting approval"
    if not row["fully_paid"]:
        return "Payment due"
    return "Allocated" if row["chest_number"] is not None else READY


class RosterModel(QAbstractTableModel):
    headers = ("PIN", "Student", "College", "Athletics events", "Chest no.", "Status")

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        column = index.column()
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return row["values"][column]
        if column in (4, 5) and role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignCenter
        if column == 5:
            bg, fg = COLORS[row["state"]]
            if role == Qt.ItemDataRole.BackgroundRole:
                return QColor(bg)
            if role == Qt.ItemDataRole.ForegroundRole:
                return QColor(fg)


class ChestNumberAllocatorDialog(QDialog):
    def refresh_data(self):
        self.refresh_candidates()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Chest numbers · IPSGM")
        self.resize(1320, 780)
        self.setMinimumSize(980, 620)
        self.records = []
        root = QVBoxLayout(self)
        root.setSpacing(12)
        bar = WrapRow()
        title = QLabel("Chest numbers")
        title.setObjectName("pageTitle")
        bar.addWidget(title, 1)
        reload_button = refresh_button(self)
        bar.addWidget(reload_button)
        self.export = QPushButton("Export visible rows")
        self.export.clicked.connect(self.export_allocations)
        bar.addWidget(self.export)
        root.addLayout(bar)
        self.hint = QLabel()
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)
        filters = WrapRow()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by PIN, name, college, event or chest number")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search athletics participants")
        filters.addWidget(self.search, 2)
        self.college_filter = Dropdown()
        self.college_filter.setSizeAdjustPolicy(Dropdown.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.college_filter.setAccessibleName("College")
        filters.addWidget(self.college_filter, 1)
        reset = QPushButton("Reset filters")
        reset.clicked.connect(self.reset_filters)
        filters.addWidget(reset)
        root.addLayout(filters)
        row = WrapRow()
        self.group = QButtonGroup(self)
        self.tabs = {}
        for state in ("All", *COLORS):
            tab = QPushButton()
            tab.setCheckable(True)
            tab.setObjectName("statusFilter")
            tab.setChecked(state == "All")
            self.group.addButton(tab)
            self.tabs[state] = tab
            row.addWidget(tab)
        root.addLayout(row)

        self.table = QTableView()
        self.model = RosterModel(self)
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(100)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 146)
        self.table.setColumnWidth(5, 164)
        add_workspace_table(self, root, self.table, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.empty, 1)
        actions = WrapRow()
        self.status = QLabel()
        actions.addWidget(self.status, 1)
        self.select_ready = QPushButton("Select all")
        self.select_ready.clicked.connect(self.select_all_eligible)
        actions.addWidget(self.select_ready)
        self.allocate = QPushButton()
        self.allocate.setObjectName("primaryButton")
        self.allocate.clicked.connect(self.allocate_selected)
        actions.addWidget(self.allocate)
        root.addLayout(actions)
        self.search.textChanged.connect(self.filter_rows)
        self.college_filter.currentIndexChanged.connect(self.filter_rows)
        self.group.buttonClicked.connect(self.filter_rows)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.refresh_candidates()

    def refresh_candidates(self):
        college = self.college_filter.currentData()
        try:
            with get_connection() as connection:
                rows = athletics_roster(connection, meet_level())
        except Exception as exc:
            self.records = []
            self.filter_rows()
            QMessageBox.critical(self, "Could not load participants", str(exc))
            return
        colleges = {}
        self.records = []
        for row in rows:
            label = f'{row["college_code"]} · {row["college_name"]}'
            colleges[row["college_id"]] = label
            state = allocation_status(row)
            values = (row["pin_number"], row["participant_name"], label,
                      row["events"], row["chest_number"] or "", state)
            self.records.append(dict(id=row["id"], college=row["college_id"], state=state,
                                     values=values, search=" ".join(map(str, values[:-1])).casefold()))
        self.college_filter.blockSignals(True)
        self.college_filter.clear()
        self.college_filter.addItem("All colleges", None)
        for key, label in colleges.items():
            self.college_filter.addItem(label, key)
        self.college_filter.setCurrentIndex(max(0, self.college_filter.findData(college)))
        self.college_filter.blockSignals(False)
        self.filter_rows()

    def reset_filters(self):
        self.tabs["All"].setChecked(True)
        self.search.clear()
        self.college_filter.setCurrentIndex(0)
        self.filter_rows()

    def filter_rows(self):
        college = self.college_filter.currentData()
        term = self.search.text().strip().casefold()
        matches = [r for r in self.records if (college is None or r["college"] == college)
                   and term in r["search"]]
        counts = Counter(r["state"] for r in matches)
        counts["All"] = len(matches)
        active = "All"
        for state, tab in self.tabs.items():
            tab.setText(f"{state}  {counts[state]}")
            if tab.isChecked():
                active = state
        visible = [r for r in matches if active == "All" or r["state"] == active]
        self.model.replace(visible)
        self.hint.setText({
            "Payment due": f"Record individual payments in Fee calculator. A full {meet_level()} fee is required.",
            "Awaiting approval": "Open Students to check eligibility and approve registrations.",
            "Rejected": "Review rejected registrations in Students before assigning numbers.",
            "Allocated": "Each number stays with the student across all athletics events.",
        }.get(active, "Select ready students to assign one number each. Existing numbers stay unchanged."))
        self.empty.setText("No matches. Try another status or reset the filters." if self.records else
                           "No athletics entries yet. Assign an event in Students or match imported Event choices.")
        getattr(self.table, "quick_view", self.table).setVisible(bool(visible))
        self.empty.setVisible(not visible)
        self.export.setEnabled(bool(visible))
        self.select_ready.setEnabled(any(r["state"] == READY for r in visible))
        self.update_selection()

    def selected_ready(self):
        return [self.model.rows[i.row()]["id"] for i in self.table.selectionModel().selectedRows()
                if self.model.rows[i.row()]["state"] == READY]

    def update_selection(self):
        count = len(self.selected_ready())
        skipped = len(self.table.selectionModel().selectedRows()) - count
        suffix = f"   ·   {skipped} skipped" if skipped else ""
        self.status.setText(f"{self.model.rowCount()} shown   ·   {count} ready selected{suffix}")
        self.allocate.setText(f"Allocate numbers ({count})" if count else "Allocate numbers")
        self.allocate.setEnabled(bool(count))

    def select_all_eligible(self):
        selection = QItemSelection()
        for i, row in enumerate(self.model.rows):
            if row["state"] == READY:
                selection.select(self.model.index(i, 0), self.model.index(i, len(self.model.headers)-1))
        self.table.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def allocate_selected(self):
        student_ids = self.selected_ready()
        if not student_ids:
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
                outcomes = ParticipantAssignmentService(connection).allocate_chest_numbers(student_ids, level=meet_level())
            skipped = len(student_ids) - len(outcomes)
            note = f"\n{skipped} skipped because approval is pending." if skipped else ""
            self.refresh_candidates()
            QMessageBox.information(
                self, "Allocation complete",
                f"Chest numbers allocated / confirmed for {len(outcomes)} student(s).{note}"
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
            columns = [i for i, name in enumerate(self.model.headers) if name != "Status"]
            sheet.append([self.model.headers[i] for i in columns])
            for row in self.model.rows:
                sheet.append([row["values"][i] for i in columns])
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
                f"Exported {self.model.rowCount()} participant rows to Excel."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
