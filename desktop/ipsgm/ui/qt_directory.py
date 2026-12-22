"""College directory model and editor for the meet dashboard."""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox,
    QVBoxLayout,
)
from ipsgm.ui.directory import COLUMNS, visible_rows


class DirectoryModel(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.records = []
        self.rows = []
        self.query = ""
        self.group = "All colleges"
        self.column = 1
        self.descending = False

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][1]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        column = COLUMNS[index.column()][0]
        if role == Qt.ItemDataRole.TextAlignmentRole and column in ("students", "staff", "total"):
            return Qt.AlignmentFlag.AlignCenter
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            value = getattr(self.rows[index.row()], column)
            return "Unassigned" if column == "rooms" and not value else value
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if column >= 0:
            self.column = column
            self.descending = order == Qt.SortOrder.DescendingOrder
            self.rebuild()

    def rebuild(self):
        rows = visible_rows(self.records, self.query, self.group,
                            COLUMNS[self.column][0], self.descending)
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class CollegeEditor(QDialog):
    def __init__(self, parent, service, record=None):
        super().__init__(parent)
        self.service = service
        self.record = record or {}
        self.setWindowTitle("Edit college" if record else "Add college")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        heading = QLabel(self.windowTitle())
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        layout.addWidget(QLabel("College code and name are required."))
        form = QFormLayout()
        self.fields = {}
        for key, label in (
            ("college_code", "College code *"), ("name", "Name *"),
            ("district", "District"), ("address", "Address"),
            ("student_strength", "Student strength"), ("contact_person", "Coordinator"),
            ("contact_phone", "Phone"), ("contact_email", "Email"),
        ):
            value = self.record.get(key)
            field = QLineEdit("" if value is None else str(value))
            self.fields[key] = field
            form.addRow(label, field)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setObjectName("error")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def save(self):
        values = {key: field.text().strip() for key, field in self.fields.items()}
        try:
            if self.record:
                self.service.update_college(self.record["id"], values)
            else:
                self.service.create_college(values)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        except Exception as exc:
            QMessageBox.critical(self, "Could not save college", str(exc))
            return
        self.accept()
