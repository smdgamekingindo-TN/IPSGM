"""PySide6 review and mapping of event names imported from college workbooks."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QHeaderView,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.event_service import EventService
from ipsgm.services.participant_import_service import ParticipantImportService


class QtEventPreferenceReviewDialog(QDialog):
    """Review imported college event choices and link them to official events."""

    HEADERS = ("PIN", "Participant", "Gender", "College event name", "Official event", "Status")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Imported Event Choices · IPSGM")
        self.resize(1260, 760)
        self.setMinimumSize(900, 580)
        with get_connection() as connection:
            self.events = [dict(row) for row in EventService(connection).list_events()]
        self.event_ids = {
            f'{row["event_code"]} · {row["event_name"]} · {row["gender_category"]}': int(row["id"])
            for row in self.events
        }
        self._build()
        self.refresh_preferences()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        title = QLabel("Imported Event Choices")
        title.setObjectName("sectionTitle")
        root.addWidget(title)
        root.addWidget(QLabel(
            "Review event names supplied by colleges in their workbooks. Unmatched names stay visible "
            "until an operator links them to an official IPSGM event."
        ))
        filters = QHBoxLayout()
        self.status = QComboBox()
        self.status.addItems(["All", "UNMATCHED", "MATCHED", "ASSIGNED"])
        self.status.currentIndexChanged.connect(self.refresh_preferences)
        self.event = QComboBox()
        self.event.addItems(list(self.event_ids) or ["No active events"])
        filters.addWidget(QLabel("Match status"))
        filters.addWidget(self.status)
        filters.addWidget(QLabel("Official event"))
        filters.addWidget(self.event, 1)
        link = QPushButton("Link Selected Choice")
        link.setObjectName("primaryButton")
        link.clicked.connect(self.resolve_selected)
        filters.addWidget(link)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_preferences)
        filters.addWidget(refresh)
        root.addLayout(filters)
        self.count = QLabel("0 imported choices")
        self.count.setObjectName("muted")
        root.addWidget(self.count)
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

    def refresh_preferences(self, *_args) -> None:
        selected = self.status.currentText()
        status = None if selected == "All" else selected
        try:
            with get_connection() as connection:
                rows = ParticipantImportService(connection).list_event_preferences(match_status=status)
            self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                official = (
                    f'{row["event_code"]} · {row["event_name"]}'
                    if row["event_id"] else "—"
                )
                values = (
                    row["pin_number"], row["participant_name"], row["gender"] or "",
                    row["source_event_name"], official, row["match_status"],
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value or ""))
                    if column in (0, 2, 5):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.table.setItem(index, column, item)
                self.table.item(index, 0).setData(Qt.ItemDataRole.UserRole, int(row["id"]))
            self.count.setText(f"{len(rows)} imported choice(s)")
        except Exception as exc:
            QMessageBox.critical(self, "Event choices failed", str(exc), parent=self)

    def resolve_selected(self) -> None:
        selected = self.table.selectionModel().selectedRows()
        event_id = self.event_ids.get(self.event.currentText())
        if not selected or event_id is None:
            QMessageBox.warning(
                self, "Select a choice",
                "Select an imported choice and an official event first.", parent=self,
            )
            return
        row = selected[0].row()
        preference_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        try:
            with get_connection() as connection:
                ParticipantImportService(connection).resolve_event_preference(
                    int(preference_id), event_id
                )
            self.refresh_preferences()
        except Exception as exc:
            QMessageBox.critical(self, "Event choice mapping failed", str(exc), parent=self)
