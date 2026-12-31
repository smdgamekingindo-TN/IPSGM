"""PySide6 database backup and restore workspace."""
from __future__ import annotations

from pathlib import Path

from ipsgm.ui.qt_refresh import refresh_button
from ipsgm.ui.qt_responsive import WrapRow, context_banner
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout,
)

from ipsgm.config import get_database_path
from ipsgm.services.database_backup_service import DatabaseBackupService


class QtDatabaseBackupDialog(QDialog):
    """Create verified SQLite backups and restore with a safety copy."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Database Backup & Restore · IPSGM")
        self.resize(680, 340)
        self.setMinimumSize(540, 290)
        self.service = DatabaseBackupService()
        self._build()

    def refresh_data(self):
        path = Path(get_database_path())
        self.database_path.setText(str(path))
        self.database_path.setToolTip(str(path))
        self.status(f"{path.name}  ·  {path.stat().st_size / 1024:,.0f} KB" if path.exists() else "Database unavailable")

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(8)
        self.status = context_banner(self, root, "Backup and restore", "Active database  ·  " + Path(get_database_path()).name)
        subtitle = QLabel("Backups are verified before saving. Restoring keeps a safety copy first.")
        subtitle.setObjectName("muted")
        root.addWidget(subtitle)

        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("Active DB:"))
        # A Windows path can be a single unbreakable word to QLabel.
        self.database_path = QLineEdit(str(get_database_path()))
        self.database_path.setReadOnly(True)
        self.database_path.setAccessibleName("Active database path")
        self.database_path.setToolTip(self.database_path.text())
        path_row.addWidget(self.database_path, 1)
        path_row.addWidget(refresh_button(self))
        root.addLayout(path_row)

        backup_row = WrapRow()
        backup_row.addWidget(QLabel("Save a verified .sqlite3 / .db copy."))
        backup_row.addStretch(1)
        create = QPushButton("Create Backup…")
        create.setObjectName("primaryButton")
        create.clicked.connect(self.create_backup)
        backup_row.addWidget(create)
        root.addLayout(backup_row)

        restore_row = WrapRow()
        restore_row.addWidget(QLabel("Replace active DB from a backup file."))
        restore_row.addStretch(1)
        restore = QPushButton("Restore from file")
        restore.setObjectName("dangerButton")
        restore.clicked.connect(self.restore_backup)
        restore_row.addWidget(restore)
        root.addLayout(restore_row)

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
            self.status("Verified backup  ·  " + Path(destination).name)
            QMessageBox.information(
                self, "Backup created",
                f"Verified database backup saved successfully:\n{result}",
            )
        except Exception as exc:
            self.status("Backup failed")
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
            self.status("Restore failed")
            QMessageBox.critical(
                self, "Restore failed",
                f"The database restore did not complete. The backup service attempted "
                f"to preserve or roll back the previous database.\n\n{exc}",
            )
