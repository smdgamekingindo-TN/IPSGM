"""PySide6 database backup and restore workspace."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QVBoxLayout,
)

from ipsgm.config import get_database_path
from ipsgm.services.database_backup_service import DatabaseBackupService


class QtDatabaseBackupDialog(QDialog):
    """Create verified SQLite backups and restore with a safety copy."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Database Backup & Restore · IPSGM")
        self.resize(820, 520)
        self.setMinimumSize(680, 420)
        self.service = DatabaseBackupService()
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        title = QLabel("Database Backup & Restore")
        title.setObjectName("sectionTitle")
        root.addWidget(title)
        root.addWidget(QLabel(
            "Protect the complete IPSGM database. Backups are verified before they are saved. "
            "Restoring first creates a separate safety copy of the current database."
        ))

        root.addWidget(QLabel("Active database"))
        self.database_path_label = QLabel(str(get_database_path()))
        self.database_path_label.setWordWrap(True)
        self.database_path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.database_path_label.setObjectName("muted")
        root.addWidget(self.database_path_label)

        backup_row = QHBoxLayout()
        backup_row.addWidget(QLabel("Create a backup"))
        backup_row.addStretch(1)
        create = QPushButton("Create Backup…")
        create.setObjectName("primaryButton")
        create.clicked.connect(self.create_backup)
        backup_row.addWidget(create)
        root.addLayout(backup_row)
        root.addWidget(QLabel(
            "Choose a destination ending in .sqlite3 or .db. The backup is created using "
            "SQLite's online backup API, then checked for integrity and IPSGM schema compatibility."
        ))

        restore_row = QHBoxLayout()
        restore_row.addWidget(QLabel("Restore from an existing backup"))
        restore_row.addStretch(1)
        restore = QPushButton("Choose Backup & Restore…")
        restore.setObjectName("dangerButton")
        restore.clicked.connect(self.restore_backup)
        restore_row.addWidget(restore)
        root.addLayout(restore_row)
        root.addWidget(QLabel(
            "Restore replaces the active database. A timestamped before-restore safety backup "
            "is retained beside the active database. Older compatible backups are migrated "
            "to the current schema automatically."
        ))

        root.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        root.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)

    def create_backup(self) -> None:
        suggested = Path(get_database_path()).with_name(
            f"ipsgm-backup-{__import__('datetime').datetime.now():%Y%m%d-%H%M%S}.sqlite3"
        )
        destination, _ = QFileDialog.getSaveFileName(
            self, "Save IPSGM Database Backup", str(suggested),
            "SQLite database (*.sqlite3 *.db);;All files (*)",
        )
        if not destination:
            return
        try:
            result = self.service.create_backup(destination)
            QMessageBox.information(
                self, "Backup created",
                f"Verified database backup saved successfully:\n{result}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Backup failed", str(exc))

    def restore_backup(self) -> None:
        source, _ = QFileDialog.getOpenFileName(
            self, "Select IPSGM Database Backup", "",
            "SQLite database (*.sqlite3 *.db);;All files (*)",
        )
        if not source:
            return
        answer = QMessageBox.warning(
            self, "Confirm database restore",
            "This will replace the active IPSGM database with the selected backup. "
            "The current database will first be preserved in a timestamped safety copy. "
            "Close other IPSGM instances before continuing.\n\nContinue with restore?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            safety_copy = self.service.restore_backup(source)
            QMessageBox.information(
                self, "Database restored",
                "The selected backup was restored and migrated successfully.\n\n"
                f"Safety copy of the previous database:\n{safety_copy}\n\n"
                "Close and reopen IPSGM to reload all data from the restored database.",
            )
            self.accept()
        except Exception as exc:
            QMessageBox.critical(
                self, "Restore failed",
                f"The database restore did not complete. The backup service attempted "
                f"to preserve or roll back the previous database.\n\n{exc}",
            )
