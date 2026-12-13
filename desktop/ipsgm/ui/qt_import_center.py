"""Card-based import centre, retaining the legacy one-file-per-data-type flow."""
from __future__ import annotations
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout
from ipsgm.ui.qt_import_dialog import QtImportDialog

IMPORT_CARDS = (
    ("Colleges", "Import college codes, names, districts and coordinator details."),
    ("Students", "Import student records, PINs, sports and games preferences."),
    ("Staff", "Import staff records and their college information."),
    ("Rooms", "Import room numbers, capacities and allocation types."),
    ("Points", "Import event scores and college results."),
)

class QtImportCenterDialog(QDialog):
    """Familiar category cards; each opens the matching Excel import workflow."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("IPSGM · Import Centre")
        self.resize(900, 700)
        self.setMinimumSize(680, 520)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 22, 26, 22)
        outer.setSpacing(14)
        header = QHBoxLayout()
        back = QPushButton("← Back to Dashboard")
        back.clicked.connect(self.reject)
        header.addWidget(back)
        header.addStretch(1)
        title = QLabel("Import Centre")
        title.setObjectName("pageTitle")
        header.addWidget(title)
        outer.addLayout(header)
        intro = QLabel("Import each data type from its own Excel workbook. Choose a category below; the workbook will be checked and its columns can be reviewed before importing.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        outer.addWidget(intro)
        for name, description in IMPORT_CARDS:
            card = QFrame()
            card.setObjectName("importCard")
            row = QHBoxLayout(card)
            row.setContentsMargins(18, 14, 18, 14)
            copy = QVBoxLayout()
            heading = QLabel(name)
            heading.setObjectName("sectionTitle")
            detail = QLabel(description)
            detail.setWordWrap(True)
            detail.setObjectName("muted")
            copy.addWidget(heading)
            copy.addWidget(detail)
            row.addLayout(copy, 1)
            choose = QPushButton(f"Choose {name} Excel file")
            choose.setObjectName("primaryButton")
            choose.clicked.connect(lambda _checked=False, value=name: self._open_import(value))
            row.addWidget(choose)
            outer.addWidget(card)
        outer.addStretch(1)
        note = QLabel("Every workbook is previewed and validated before records are saved.")
        note.setObjectName("muted")
        outer.addWidget(note)

    def _open_import(self, dataset: str):
        dialog = QtImportDialog(self)
        index = dialog.dataset.findText(dataset)
        if index >= 0:
            dialog.dataset.setCurrentIndex(index)
        dialog.dataset.setEnabled(False)
        if dialog.exec():
            self.accept()
