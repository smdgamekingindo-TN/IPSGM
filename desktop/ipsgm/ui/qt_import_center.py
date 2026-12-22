"""Choose a workbook category or prepare an empty Excel template."""
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QVBoxLayout,
)
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from ipsgm.ui.qt_import_dialog import QtImportDialog


TEMPLATES = {
    "Colleges": ("College Code", "College Name", "District", "Student Strength",
                 "Coordinator", "Contact Phone"),
    "Students": ("College Code", "PIN Number", "Participant Name", "Gender", "Date of Birth",
                 "Branch", "Mobile", "Sports", "Games"),
    "Staff": ("College Code", "Staff Name", "Staff Code", "Gender", "Designation",
              "Mobile", "Staff Category", "Games"),
    "Rooms": ("Room Number", "Capacity", "Room Type"),
}


def save_template(dataset, path):
    book = Workbook()
    sheet = book.active
    sheet.title = dataset
    sheet.freeze_panes = "A2"
    sheet.append(TEMPLATES[dataset])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2059CE")
        column = sheet.column_dimensions[cell.column_letter]
        column.width = max(20, len(cell.value) + 6)
        if cell.value in {"College Code", "PIN Number", "Staff Code", "Mobile", "Contact Phone", "Room Number"}:
            column.number_format = "@"
    book.save(path)


class QtImportCenterDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import from Excel · IPSGM")
        self.resize(880, 560)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)
        bar = QHBoxLayout()
        back = QPushButton("←  Dashboard")
        back.clicked.connect(self.reject)
        bar.addWidget(back)
        bar.addStretch()
        title = QLabel("Import from Excel")
        title.setObjectName("pageTitle")
        bar.addWidget(title)
        root.addLayout(bar)
        intro = QLabel("Choose one type of record at a time. Use your own workbook or save a blank template and fill it in from row 2.")
        intro.setWordWrap(True)
        root.addWidget(intro)
        grid = QGridLayout()
        grid.setSpacing(12)
        root.addLayout(grid, 1)
        descriptions = {
            "Colleges": "Start here. Give each college a unique code and a name. Use the same code in other files.",
            "Students": "Include the student’s PIN, name and college code. Add sports and games in separate columns.",
            "Staff": "Include the staff member’s name and college code. Use Participating Faculty or Officiating for the category.",
            "Rooms": "Enter a room number and capacity. In separate mode, set Room Type to STUDENT or STAFF. Import also allocates rooms.",
        }
        for index, (dataset, description) in enumerate(descriptions.items()):
            card = QFrame()
            card.setObjectName("importCard")
            grid.addWidget(card, *divmod(index, 2))
            box = QVBoxLayout(card)
            box.setContentsMargins(16, 16, 16, 16)
            label = QLabel(dataset)
            label.setObjectName("sectionTitle")
            box.addWidget(label)
            detail = QLabel(description)
            detail.setWordWrap(True)
            detail.setObjectName("muted")
            box.addWidget(detail, 1)
            actions = QHBoxLayout()
            template = QPushButton("Save template")
            template.clicked.connect(lambda checked=False, key=dataset: self.export_template(key))
            actions.addWidget(template)
            choose = QPushButton(f"Import {dataset.lower()}")
            choose.setObjectName("primaryButton")
            choose.clicked.connect(lambda checked=False, key=dataset: self.open_import(key))
            actions.addWidget(choose)
            box.addLayout(actions)
        note = QLabel("Before importing a large file, save a copy of your database using Backup & restore.")
        note.setWordWrap(True)
        root.addWidget(note)

    def export_template(self, dataset):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save blank template", f"IPSGM-{dataset}.xlsx", "Excel workbook (*.xlsx)"
        )
        if path:
            try:
                save_template(dataset, path if path.lower().endswith(".xlsx") else path + ".xlsx")
            except Exception as exc:
                QMessageBox.critical(self, "Template could not be saved", str(exc))

    def open_import(self, dataset):
        dialog = QtImportDialog(self)
        dialog.dataset.setCurrentText(dataset)
        dialog.dataset.setEnabled(False)
        if dialog.exec():
            self.accept()
        dialog.deleteLater()
