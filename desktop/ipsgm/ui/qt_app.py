"""Initial PySide6 application shell for the desktop UI migration.

This is deliberately separate from the production Tkinter entry point until
all existing desktop workflows have been ported and verified.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMainWindow,
    QVBoxLayout,
    QWidget,
)


class IPSGMQtApplication(QMainWindow):
    """Qt-based shell used to migrate IPSGM desktop screens incrementally."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("IPSGM Management")
        self.resize(1280, 820)
        self.setMinimumSize(900, 620)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QWidget(self)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        header = QFrame()
        header.setObjectName("header")
        header_layout = QVBoxLayout(header)
        title = QLabel("IPSGM · Meet Control Centre")
        title.setObjectName("title")
        subtitle = QLabel("Inter Polytechnic Sports & Games Meet")
        subtitle.setObjectName("subtitle")
        header_layout.addWidget(title)
        header_layout.addWidget(subtitle)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(28, 24, 28, 24)
        status = QLabel("PySide6 migration workspace")
        status.setObjectName("sectionTitle")
        status.setAlignment(Qt.AlignmentFlag.AlignLeft)
        explanation = QLabel(
            "The Qt application shell is running. Existing registration, "
            "eligibility, allocation, payment and reporting workflows will "
            "be migrated into Qt screens in separate tested steps."
        )
        explanation.setWordWrap(True)
        explanation.setObjectName("bodyText")
        content_layout.addWidget(status)
        content_layout.addWidget(explanation)
        content_layout.addStretch(1)

        root_layout.addWidget(header)
        root_layout.addWidget(content)
        self.setCentralWidget(root)
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #f3f5f9; color: #17243a; }
            QFrame#header { background: #17243a; }
            QLabel#title { color: #ffffff; font-size: 25px; font-weight: 700; }
            QLabel#subtitle { color: #c4cede; font-size: 12px; }
            QLabel#sectionTitle { font-size: 21px; font-weight: 700; }
            QLabel#bodyText { color: #526176; font-size: 14px; }
            """
        )


def create_application() -> QApplication:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("IPSGM Management")
    app.setOrganizationName("IPSGM")
    return app
