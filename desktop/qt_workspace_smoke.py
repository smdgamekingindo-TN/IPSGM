"""Construct every migrated Qt workspace against a disposable migrated database."""
from __future__ import annotations

import os
import tempfile

from PySide6.QtWidgets import QApplication


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ipsgm-qt-smoke-") as data_dir:
        os.environ["IPSGM_DATA_DIR"] = data_dir

        from ipsgm.database.connection import get_connection
        from ipsgm.database.migrations import run_migrations

        with get_connection() as connection:
            run_migrations(connection)

        from ipsgm.ui.qt_app import (
            IPSGMQtApplication, ChestNumberAllocatorDialog,
            StaffManagementDialog,
            StudentManagementDialog,
        )
        from ipsgm.ui.qt_database_backup_dialog import QtDatabaseBackupDialog
        from ipsgm.ui.qt_event_preferences_dialog import QtEventPreferenceReviewDialog
        from ipsgm.ui.qt_import_dialog import QtImportDialog
        from ipsgm.ui.qt_import_center import QtImportCenterDialog
        from ipsgm.ui.qt_settings_dialog import QtSettingsDialog
        from ipsgm.ui.qt_theme import apply_theme
        from ipsgm.ui.qt_money_dialog import QtMoneyCalculatorDialog
        from ipsgm.ui.qt_payment_dialog import QtPaymentManagementDialog
        from ipsgm.ui.qt_points_dialog import QtPointsEntryDialog, QtWinningsDialog
        from ipsgm.ui.qt_room_dialog import QtRoomAllocationDialog

        app = QApplication([])
        from PySide6.QtWidgets import QMessageBox
        from ipsgm.services.college_service import CollegeService
        from ipsgm.ui.qt_directory import CollegeEditor

        errors = []
        QMessageBox.critical = lambda _, title, message, *args: errors.append((title, message))
        service = CollegeService()
        key = service.create_college(dict(college_code="C1", name="Example", student_strength=0))
        dashboard = IPSGMQtApplication()
        dashboard.show()
        assert dashboard.thread_pool.waitForDone(10000)
        app.processEvents()
        assert dashboard.model.rowCount() == 1, errors
        dashboard.table.selectRow(0)
        assert dashboard._selected_id() == key
        dashboard.search_input.setText("missing")
        assert dashboard._selected_id() is None
        assert dashboard.model.rowCount() == 0
        assert dashboard.stat_labels[0].text() == "1"
        dashboard.search_input.clear()
        assert dashboard.model.rowCount() == 1
        editor = CollegeEditor(dashboard, service, service.get_college(key))
        assert editor.fields["student_strength"].text() == "0"
        editor.close()
        dashboard.close()
        # Room allocation provisions the configured host college through the existing service.
        dialogs = [
            StudentManagementDialog(None),
            StaffManagementDialog(None),
            ChestNumberAllocatorDialog(None),
            QtImportDialog(None),
            QtImportCenterDialog(None),
            QtSettingsDialog(None),
            QtRoomAllocationDialog(None),
            QtMoneyCalculatorDialog(None),
            QtPaymentManagementDialog(None),
            QtEventPreferenceReviewDialog(None),
            QtPointsEntryDialog(None),
            QtWinningsDialog(None),
            QtDatabaseBackupDialog(None),
        ]
        apply_theme('dark')
        apply_theme('light')
        for dialog in dialogs:
            dialog.close()
        app.processEvents()
        assert not errors, errors
        print(f"Constructed and closed {len(dialogs)} migrated Qt workspaces successfully.")


if __name__ == "__main__":
    main()
