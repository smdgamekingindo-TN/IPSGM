"""PySide6 translation of the original CustomTkinter ImportCenterWindow layout."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from ipsgm.ui.qt_import_dialog import QtImportDialog


IMPORT_TYPES = (
    ("Colleges", "Import college master records", "Colleges"),
    ("Students", "Import student PINs and participant details", "Students"),
    ("Staff", "Import participating faculty and officiating staff", "Staff"),
    ("Rooms", "Import room inventory and automatically allocate participants", "Rooms"),
)


class QtImportCenterDialog(QDialog):
    """Keep the original category-card order, text, alignment and spacing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("IPSGM · Import Centre")
        self.resize(1180, 760)
        self.setMinimumSize(760, 560)
        self._import_dialogs = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(scroll)

        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 12, 24, 18)
        layout.setSpacing(0)

        top_bar = QHBoxLayout()
        back = QPushButton("← Back to Dashboard")
        back.setFixedSize(175, 36)
        back.clicked.connect(self.reject)
        top_bar.addWidget(back)
        top_bar.addStretch(1)
        title = QLabel("Import Centre")
        title.setObjectName("pageTitle")
        top_bar.addWidget(title)
        layout.addLayout(top_bar)
        layout.addSpacing(12)

        intro = QLabel(
            "Import each data type from its own Excel file. Each option opens a separate "
            "file picker and validates only that data type."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(12)

        for title_text, description, dataset in IMPORT_TYPES:
            card = QFrame()
            card.setObjectName("importCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 10, 14, 12)
            card_layout.setSpacing(3)

            heading = QLabel(title_text)
            heading.setObjectName("sectionTitle")
            card_layout.addWidget(heading)

            detail = QLabel(description)
            detail.setObjectName("muted")
            card_layout.addWidget(detail)

            actions = QHBoxLayout()
            actions.addStretch(1)
            choose = QPushButton(f"Choose {title_text} Excel file")
            choose.setFixedWidth(190)
            choose.clicked.connect(
                lambda _checked=False, value=dataset: self._open_import(value)
            )
            actions.addWidget(choose)
            card_layout.addLayout(actions)

            layout.addWidget(card)
            layout.addSpacing(6)

        footer = QLabel(
            "Choose the data category you want to import. Each category uses its own "
            "Excel file and validation workflow."
        )
        footer.setObjectName("muted")
        footer.setWordWrap(True)
        layout.addSpacing(8)
        layout.addWidget(footer)
        layout.addStretch(1)

    def _open_import(self, dataset: str) -> None:
        dialog = QtImportDialog(self)
        index = dialog.dataset.findText(dataset)
        if index >= 0:
            dialog.dataset.setCurrentIndex(index)
        dialog.dataset.setEnabled(False)
        self._import_dialogs.append(dialog)
        if dialog.exec():
            self.accept()
