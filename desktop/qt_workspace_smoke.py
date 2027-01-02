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
        from ipsgm.ui.qt_settings_dialog import QtSettingsDialog, StaffEventSettings
        from ipsgm.ui.qt_workspace import prepare_workspace
        from ipsgm.ui.qt_theme import apply_theme
        from ipsgm.ui.qt_money_dialog import QtMoneyCalculatorDialog
        from ipsgm.ui.qt_payment_dialog import QtPaymentManagementDialog
        from ipsgm.ui.qt_points_dialog import QtPointsEntryDialog, QtWinningsDialog, ResultsExportDialog
        from ipsgm.ui.qt_event_selection_dialog import QtEventSelectionDialog
        from ipsgm.ui.qt_room_dialog import QtRoomAllocationDialog

        app = QApplication([])
        from PySide6.QtCore import QTimer
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox
        from ipsgm.services.college_service import CollegeService
        from ipsgm.ui.qt_directory import CollegeEditor

        errors = []
        QMessageBox.critical = lambda _, title, message, *args: errors.append((title, message))
        service = CollegeService()
        dashboard = IPSGMQtApplication()
        dashboard.show()
        assert dashboard.thread_pool.waitForDone(10000)
        app.processEvents()
        assert dashboard.welcome.isVisible(), errors
        from ipsgm.ui.qt_guide import MeetGuide
        guide = MeetGuide(dashboard)
        guide.choose(dashboard.open_student_management)
        assert guide.action == dashboard.open_student_management
        key = service.create_college(dict(college_code="C1", name="Example", student_strength=0))
        QTest.qWait(400)
        assert dashboard.model.rowCount() == 0
        dashboard.refresh_dashboard()
        assert dashboard.thread_pool.waitForDone(10000)
        app.processEvents()
        assert dashboard.model.rowCount() == 1, errors
        assert not dashboard.welcome.isVisible()
        dashboard.table.selectRow(0)
        assert dashboard._selected_id() == key
        dashboard.search_input.setText("missing")
        assert dashboard._selected_id() is None
        assert dashboard.model.rowCount() == 0
        assert dashboard.stat_labels[0].text() == "1"
        assert dashboard.reset_filters.isVisible()
        dashboard.reset_filters.click()
        assert dashboard.model.rowCount() == 1
        editor = CollegeEditor(dashboard, service, service.get_college(key))
        assert set(editor.fields) == {"college_code", "name", "contact_person", "contact_phone"}
        editor.close()
        dashboard.close()
        # Two eligible athletes and one unpaid athlete exercise real selection and refresh.
        with get_connection() as connection:
            event_id = connection.execute(
                "SELECT id FROM events WHERE sport_type='athletics' AND is_active=1 LIMIT 1"
            ).fetchone()[0]
            connection.execute(
                """INSERT INTO import_batches
                   (id,college_id,source_file,source_sheet,status,total_rows,inserted_rows)
                   VALUES ('test-batch',?,'example.xlsx','Students','COMPLETED',3,3)""", (key,)
            )
            for index in range(3):
                sid = connection.execute(
                    """INSERT INTO students (college_id,pin_number,participant_name,approval_status)
                       VALUES (?,?,?,'APPROVED')""", (key, f"PIN{index}", f"Athlete {index}")
                ).lastrowid
                connection.execute(
                    """INSERT INTO participant_event_preferences
                       (student_id,import_batch_id,source_event_name,event_id,match_status)
                       VALUES (?,'test-batch','Sports: Track',?,'MATCHED')""", (sid, event_id)
                )
                if index < 2:
                    connection.execute(
                        """INSERT INTO payment_records
                           (receipt_number,college_id,charge_code,level_code,amount_paise,paid_on,payment_method,notes)
                           SELECT ?,?,charge_code,'REGIONAL',amount_paise,'2026-01-01','UPI',?
                           FROM fee_rules WHERE charge_code='STUDENT_REGIONAL'""",
                        (f"TEST-{sid}", key, f"PERSON_PAYMENT|STUDENT|{sid}|REGIONAL"),
                    )
        from pathlib import Path
        from unittest.mock import patch
        from PySide6.QtWidgets import QFileDialog, QPushButton
        from ipsgm.ui.qt_receipts import ReceiptHistory

        dashboard.show()
        dashboard.open_student_management()
        students = dashboard.findChild(StudentManagementDialog)
        assert students.isVisible() and not students.isModal()
        row = next(i for i in range(3) if students.table.item(i, 0).text() == "PIN0")
        students.table.cellClicked.emit(row, 0)
        assert students.pin.isEnabled() and students.pin.selectedText() == "PIN0"
        students.pin.setText("pin 1")
        assert "PIN already registered" in students.entry_info.text()
        students.pin.setText("new0")
        with get_connection() as connection:
            connection.execute("UPDATE students SET participant_name='Renamed' WHERE pin_number='PIN2'")
        QTest.qWait(400)
        assert not any(students.table.item(i, 1).text() == "Renamed" for i in range(3))
        refresh = next(b for b in students.findChildren(QPushButton) if b.text() == "Refresh")
        refresh.click()
        assert students.pin.text() == "new0"
        with patch("ipsgm.ui.qt_app.get_connection", side_effect=AssertionError("Unexpected DB read")):
            students.search.setText("Renamed")
            students._filter_students()
            assert students.table.rowCount() == 1
            students.search.clear()
            students._filter_students()
            assert students.table.rowCount() == 3
        assert any(students.table.item(i, 1).text() == "Renamed" for i in range(3))
        buttons = students.findChildren(QPushButton)
        assert not any(b.text() == "Student template" for b in buttons)
        launch = next(b for b in buttons if b.text() == "Import Students")
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")) as picker:
            launch.click()
            picker.assert_called_once()
            assert "Athletics" in picker.call_args.args[1]
        assert not any(hasattr(students, key) for key in ("dob", "mobile", "branch", "year_of_study"))
        assert students.approval_filter.findText("DOB issues") == -1
        back = next(b for b in students.findChildren(QPushButton) if "Dashboard" in b.text())
        back.click()
        with get_connection() as connection:
            connection.execute("UPDATE students SET participant_name='Updated' WHERE pin_number='PIN2'")
        QTest.qWait(350)
        dashboard.open_student_management()
        assert not any(students.table.item(i, 1).text() == "Updated" for i in range(3))
        refresh.click()
        assert any(students.table.item(i, 1).text() == "Updated" for i in range(3))
        assert students.isVisible() and students.pin.text() == "new0"
        assert len(dashboard.findChildren(StudentManagementDialog)) == 1
        with patch.object(QMessageBox, "information"):
            students.save_student()
        with get_connection() as connection:
            assert connection.execute("SELECT id FROM students WHERE pin_number='NEW0'").fetchone()
        with patch.object(QMessageBox, "information") as info:
            students.show_eligibility(0, 0)
            assert "DOB" not in info.call_args.args[2] and "Age " not in info.call_args.args[2]
        students.select_all()
        with patch.object(QMessageBox, "information") as info, patch(
            "ipsgm.ui.qt_app._confirm_override", return_value=False
        ):
            students.approve_selected()
            assert info.call_args.args[1] == "Approval result", errors
            assert "birth" not in info.call_args.args[2].lower()
        dashboard.open_money_calculator()
        calculator = dashboard.findChild(QtMoneyCalculatorDialog)
        assert calculator.receipt_type.currentText() == "Students only"
        calculator.receipt_type.setCurrentText("Separate")
        calculator.open_receipts({"TEST-1", "TEST-2"})
        history = calculator.findChild(ReceiptHistory)
        assert history.options() == dict(level="Regional", kind="Separate", include_institution=False)
        history.kind.setCurrentText("Students only")
        assert calculator.receipt_type.currentText() == "Students only"
        assert len(history.table.selectionModel().selectedRows()) == 2, errors
        pdf = Path(data_dir) / "receipt.pdf"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(pdf), "")), patch.object(QMessageBox, "information"):
            history.export()
        assert pdf.exists() and pdf.read_bytes().startswith(b"%PDF"), errors
        history.search.setText("NEW0")
        assert sum(not history.table.isRowHidden(i) for i in range(2)) == 1
        assert not history.save.isEnabled()
        history.close()
        calculator.close()
        students.close()
        assert dashboard.thread_pool.waitForDone(10000)
        app.processEvents()
        dashboard.open_student_management()
        settings = QtSettingsDialog(dashboard)
        settings.level.setCurrentText("State")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            settings._save()
        from ipsgm.app_settings import meet_level
        assert meet_level() == "Regional"
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            settings._save()
        assert meet_level() == "State"
        state_fees = QtMoneyCalculatorDialog(None)
        assert state_fees.level_filter.count() == 1 and state_fees.level_filter.currentText() == "State"
        state_receipts = ReceiptHistory(state_fees)
        state_receipts.reload()
        assert state_receipts.table.rowCount() == 0
        state_roster = ChestNumberAllocatorDialog(None)
        state_roster.refresh_candidates()
        state_roster.select_ready.click()
        assert not state_roster.selected_ready()
        state_fees.close()
        state_roster.close()
        settings = QtSettingsDialog(None)
        assert settings.level.currentText() == "State"
        settings.level.setCurrentText("Regional")
        settings._save()
        assert dashboard.thread_pool.waitForDone(10000)
        app.processEvents()
        dashboard.close()
        roster = ChestNumberAllocatorDialog(None)
        roster.refresh_candidates()
        assert roster.model.rowCount() == 3, errors
        roster.select_ready.click()
        assert len(roster.selected_ready()) == 2
        roster.search.setText("PIN2")
        assert not roster.allocate.isEnabled() and roster.model.rowCount() == 1
        roster.tabs["Ready"].click()
        assert roster.model.rowCount() == 0
        roster.reset_filters()
        assert roster.model.rowCount() == 3
        roster.close()
        fees = QtMoneyCalculatorDialog(None)
        fees.payment_filter.setCurrentText("Unpaid")
        fees.table.selectAll()
        assert [person["code"] for person in fees.selected_people()] == ["PIN2"], errors
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            fees.collect_button.click()
        assert not hasattr(fees, "method")
        with get_connection() as connection:
            assert connection.execute("SELECT payment_method FROM payment_records ORDER BY id DESC LIMIT 1").fetchone()[0] == "CASH"
        issued = fees.findChild(ReceiptHistory)
        assert issued and issued.isVisible() and issued.college.currentData() == key, errors
        assert len(issued.table.selectionModel().selectedRows()) == 1
        with patch.object(QFileDialog, "getExistingDirectory", return_value=data_dir), patch.object(QMessageBox, "information"):
            issued.export_separate()
        assert len(list(Path(data_dir).glob("IPSGM-receipts-*/*.pdf"))) == 1, errors
        assert issued.panel.isHidden()
        fees.payment_filter.setCurrentText("All statuses")
        fees.search.setText("PIN2")
        fees.table.selectAll()
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Yes):
            fees.reverse_button.click()
        assert issued.table.rowCount() == 2, errors
        fees.search.clear()
        fees.payment_filter.setCurrentText("Unpaid")
        issued.close()
        fees.type_filter.setCurrentText("Staff")
        assert not list(fees.selected_people())
        fees.type_filter.setCurrentText("Students")
        fees.search.setText("NEW0")
        assert not fees.collect_button.isEnabled()
        fees.close()
        payments = QtPaymentManagementDialog(None)
        assert not hasattr(payments, "balance_table")
        assert not hasattr(payments, "receipts_table")
        assert not hasattr(payments, "reference")
        assert not hasattr(payments, "charge")
        assert not hasattr(payments, "notes")
        assert payments.amount.isReadOnly() and payments.paid_amount.isReadOnly()
        assert not hasattr(payments, "method") and not hasattr(payments, "transaction_id")
        payments.close()
        event_selection = QtEventSelectionDialog(None)
        event_selection.college.setCurrentIndex(event_selection.college.findData(key))
        event_selection.participant_type.setCurrentText("Students")
        event_selection.event_type.setCurrentText("Sports")
        event_selection.event_combo.setCurrentIndex(event_selection.event_combo.findData(event_id))
        assert event_selection.table.rowCount() == 3, errors
        assert not event_selection.table.isColumnHidden(0)
        assert event_selection.table.columnCount() == 7
        assert event_selection.table.horizontalHeaderItem(6).text() == "Other Events"
        assert event_selection.table.horizontalHeaderItem(1).text() == "PIN"
        with get_connection() as connection:
            pending_id = connection.execute(
                """INSERT INTO students (college_id,pin_number,participant_name,approval_status)
                   VALUES (?,?,?,'PENDING')""", (key, "PIN_PEND", "Pending Athlete")
            ).lastrowid
            connection.execute(
                """INSERT INTO participant_event_preferences
                   (student_id,import_batch_id,source_event_name,event_id,match_status)
                   VALUES (?,'test-batch','Sports: Track',?,'MATCHED')""", (pending_id, event_id)
            )
            staff_event_id = connection.execute(
                "SELECT id FROM staff_events WHERE is_active=1 LIMIT 1"
            ).fetchone()[0]
            level_id = connection.execute(
                "SELECT id FROM competition_levels WHERE code='REGIONAL'"
            ).fetchone()[0]
            staff_id = connection.execute(
                """INSERT INTO staff_members (college_id,staff_code,full_name,staff_category,approval_status)
                   VALUES (?,?,?,'PARTICIPATING_FACULTY','PENDING')""", (key, "CFMS123", "Faculty One")
            ).lastrowid
            connection.execute(
                """INSERT INTO staff_event_assignments (staff_id,staff_event_id,competition_level_id)
                   VALUES (?,?,?)""", (staff_id, staff_event_id, level_id)
            )
        from openpyxl import load_workbook

        def check_event_export(expected):
            path = Path(data_dir) / f"events-{expected}.xlsx"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")), \
                 patch.object(QMessageBox, "information"), patch.object(QMessageBox, "warning") as warn:
                event_selection.export_button.click()
                assert not warn.called, warn.call_args
            book = load_workbook(path)
            headers, *records = book.active.values
            assert len(records) == expected
            assert headers[:2] == ("College Code", "College Name")
            table = event_selection.table
            columns = [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())]
            for index, record in enumerate(records):
                assert record[:2] == ("C1", "Example")
                assert tuple(table.item(index, columns.index(h)).text() for h in headers[:2]) == record[:2]
            assert "Approval" not in headers and "Status" not in headers
            assert all("PENDING" not in row and "APPROVED" not in row for row in records)
            assert all(row[headers.index("Events")] for row in records)
            book.close()
            return headers, records

        event_selection.refresh_participants()
        assert event_selection.table.rowCount() == 4, errors
        event_selection.event_type.setCurrentText("Games")
        assert event_selection.table.isColumnHidden(0)
        assert event_selection.table.rowCount() == 0, errors
        assert not event_selection.export_button.isEnabled()
        event_selection.participant_type.setCurrentText("Staff")
        assert event_selection.event_type_wrap.isHidden()
        assert event_selection.table.isColumnHidden(0)
        assert event_selection.table.horizontalHeaderItem(1).text() == "CFMS ID"
        event_selection.event_combo.setCurrentText("All")
        assert event_selection.table.rowCount() == 1, errors
        assert event_selection.table.item(0, 1).text() == "CFMS123"
        headers, records = check_event_export(1)
        assert "Chest No." not in headers and records[0][headers.index("CFMS ID")] == "CFMS123"
        event_selection.participant_type.setCurrentText("Students")
        event_selection.event_type.setCurrentText("Sports")
        event_selection.event_combo.setCurrentText("All")
        assert event_selection.table.rowCount() == 4, errors
        headers, records = check_event_export(4)
        assert "Chest No." in headers and "PIN" in headers
        event_selection.close()
        # Room allocation provisions the configured host college through the existing service.
        dialogs = [
            StudentManagementDialog(None),
            StaffManagementDialog(None),
            ChestNumberAllocatorDialog(None),
            QtSettingsDialog(None),
            QtRoomAllocationDialog(None),
            QtMoneyCalculatorDialog(None),
            QtPaymentManagementDialog(None),
            QtPointsEntryDialog(None),
            QtWinningsDialog(None),
            QtDatabaseBackupDialog(None),
            QtEventSelectionDialog(None),
        ]
        from pathlib import Path
        from openpyxl import load_workbook

        for dialog in dialogs:
            buttons = [b for b in dialog.findChildren(QPushButton) if b.text() == "Refresh"]
            assert len(buttons) == 1, type(dialog)
            buttons[0].click()
        assert not errors, errors
        for dialog in dialogs:
            if not isinstance(dialog, (QtPointsEntryDialog, QtWinningsDialog)):
                continue
            opener = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Export Excel")
            opener.click()
            opener.click()
            picker = dialog.findChild(ResultsExportDialog)
            assert picker.isVisible() and len(dialog.findChildren(ResultsExportDialog)) == 1
            choices = [b for b in picker.findChildren(QPushButton) if b.property("report")]
            assert all(b.isVisible() for b in choices)
            assert sorted(b.property("report") for b in choices) == [
                "Final", "Games", "Sports", "Winners", "Winners", "Winners"]
            for index, action in enumerate(choices):
                path = Path(data_dir) / f"{type(dialog).__name__}-{index}-{action.text()}.xlsx"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")), \
                     patch.object(QMessageBox, "information"), patch.object(QMessageBox, "warning") as warn:
                    action.click()
                    assert not warn.called, warn.call_args
                book = load_workbook(path)
                if action.property("report") == "Winners":
                    assert book.sheetnames == [action.text()]
                    headers = tuple(book.active.values)[1]
                    if action.text() == "Sports":
                        assert headers == ("Event", "Place", "College Name", "College Code", "PIN", "Name")
                    else:
                        assert headers == ("Event", "1st", "2nd")
                else:
                    assert book.active.cell(1, book.active.max_column).value == "Total"
                    assert book.active["A1"].value != "Rank"
                book.close()
            picker.close()
        students, staff = dialogs[:2]
        assert not hasattr(students, "gender") and "Gender" not in students.HEADERS
        assert not any(hasattr(staff, key) for key in ("designation", "mobile", "category"))
        assert staff.table.columnCount() == 5
        assert "Staff mobile" not in fees.HEADERS
        assert students.table.columnCount() == 6
        assert students.HEADERS == ("PIN", "Participant", "College", "Sports", "Games", "Approval")
        assert students.table.item(0, students.HEADERS.index("Approval")).text() == "APPROVED"
        students._load_selected_form(0, 0)
        students.clear_form()
        from ipsgm.ui.qt_excel import visible_rows
        from ipsgm.services.meet_excel import write_workbook
        from PySide6.QtWidgets import QPushButton
        assert not hasattr(dashboard, "open_import_center")
        for kind, dialog in (("Students", students), ("Staff", staff), ("Rooms", dialogs[4])):
            labels = {button.text() for button in dialog.findChildren(QPushButton)}
            assert {f"Import {kind}", f"Export {kind}"} <= labels
            path = Path(data_dir) / f"{kind}.xlsx"
            write_workbook(path, kind, visible_rows(dialog, kind))
            book = load_workbook(path)
            assert book.active.title == kind
            headers = {cell.value for cell in book.active[1]}
            assert not {"Status", "Approval", None} & headers
            if kind == "Students":
                assert headers == {"College Code", "College Name", "PIN", "Participant Name", "Sports", "Games"}
            else:
                assert not {"Mobile", "DOB", "Designation", "Staff Category"} & headers
            book.close()
        QMessageBox.warning = QMessageBox.critical
        # Exercise the actual Qt import preview, including cancellation before any write.
        from PySide6.QtCore import QTimer
        from ipsgm.ui.qt_excel import import_excel
        from openpyxl import Workbook
        entry_path = Path(data_dir) / "registration.xlsx"
        entries = Workbook()
        sheet = entries.active
        sheet["A4"] = "GAMES DETAILED ENTRY FORM (BOYS)"
        sheet["A5"] = "NAME OF THE POLYTECHNIC & CODE: Andhra Polytechnic, 010"
        sheet.append(["Sl.No", "NAME OF THE PARTICIPANT", "PIN", "Kabaddi", "Chess"])
        sheet.append([1, "Arun Kumar", "24010-EC-099", "✓", "X"])
        entries.save(entry_path)
        entries.close()
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(entry_path)], "")), \
                patch.object(QMessageBox, "information"):
            for accept in (False, True):
                def answer_preview():
                    dialog = app.activeModalWidget()
                    if dialog and dialog.windowTitle() == "Review student import":
                        dialog.done(int(accept))
                    else:
                        QTimer.singleShot(10, answer_preview)
                QTimer.singleShot(0, answer_preview)
                import_excel(students, "Students")
                with get_connection() as connection:
                    imported = connection.execute(
                        "SELECT * FROM students WHERE pin_number='24010-EC-099'"
                    ).fetchall()
                    assert len(imported) == int(accept), errors
                    if accept:
                        assert not imported[0]["date_of_birth"]
                        assert "remarks" not in imported[0].keys()
                        assert connection.execute(
                            "SELECT COUNT(*) FROM participant_event_preferences WHERE student_id=?",
                            (imported[0]["id"],)
                        ).fetchone()[0] == 2
        rules = StaffEventSettings()
        assert rules.events
        rules.format.setCurrentText("Team")
        assert rules.substitutes.isEnabled() and rules.players.minimum() == 2
        rules.substitutes.setValue(3)
        rules.format.setCurrentText("Individual")
        assert not rules.substitutes.isEnabled() and rules.substitutes.value() == 0
        rules.save_event()
        assert rules.result() == 1, errors
        from PySide6.QtWidgets import QScrollArea
        from PySide6.QtTest import QTest
        layout_errors = []
        for dialog in dialogs:
            if isinstance(dialog, (QtSettingsDialog, QtWinningsDialog)):
                continue
            if isinstance(dialog, QtDatabaseBackupDialog):
                long_path = "C:\\Users\\" + "LongAccountName" * 10 + "\\IPSGM\\ipsgm.sqlite3"
                dialog.database_path.setText(long_path)
                assert dialog.database_path.isReadOnly() and dialog.database_path.text() == long_path
            prepare_workspace(dialog)
            if isinstance(dialog, QtEventSelectionDialog):
                dialog.summary.setText("24 students found for " + "Government Polytechnic " * 6 + " · Sports · All")
            dialog.show()
            for width, height in ((1024, 640), (640, 430), (700, 480)):
                dialog.resize(width, height)
                app.processEvents()
                area = dialog.findChild(QScrollArea)
                # A scrollbar visibility change posts another viewport resize.
                # Wait for that event before checking the final usable width.
                for _ in range(10):
                    if not area.horizontalScrollBar().maximum():
                        break
                    QTest.qWait(20)
                body = area.widget()
                assert body.layout() is not None
                overflow = area.horizontalScrollBar().maximum()
                bar = area.verticalScrollBar()
                bar.setValue(bar.maximum())
                if (dialog.width() != width or dialog.height() != height or overflow
                        or body.geometry().bottom() >= area.viewport().height()):
                    minimums = [body.layout().itemAt(i).minimumSize().width()
                                for i in range(body.layout().count())]
                    layout_errors.append(
                        f"{dialog.windowTitle()} requested {width}x{height}, got {dialog.size()}, "
                        f"viewport {area.viewport().size()}, body {body.size()}, "
                        f"overflow {overflow}px, minimum widths {minimums}"
                    )
                bar.setValue(0)
            dialog.hide()
        assert not layout_errors, "\n".join(layout_errors)
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QComboBox
        from ipsgm.ui.qt_dropdown import Dropdown

        controls = [box for dialog in dialogs for box in dialog.findChildren(QComboBox)]
        assert controls and all(isinstance(box, Dropdown) for box in controls)
        picker = Dropdown()
        picker.addItem("Regional", 1)
        picker.addItem("State", 2)
        picker.addItem("College with a much longer name than the available field", 3)
        picker.setFixedWidth(150)
        for theme in ("dark", "light"):
            apply_theme(theme)
            picker.setCurrentIndex(0)
            picker.show()
            app.processEvents()
            assert not picker.grab().isNull()
            picker.showPopup()
            app.processEvents()
            menu = picker.view()
            assert menu.isVisible() and menu.minimumWidth() > picker.width()
            assert menu.sizeHintForRow(0) >= 34
            assert not menu.grab().isNull()
            picker.hidePopup()
            QTest.keyClick(picker, Qt.Key.Key_Down)
            assert picker.currentData() == 2
            picker.setEnabled(False)
            assert not picker.grab().isNull()
            picker.setEnabled(True)
        picker.close()
        for dialog in dialogs:
            dialog.close()
        app.processEvents()
        assert not errors, errors
        print(f"Constructed and closed {len(dialogs)} migrated Qt workspaces successfully.")


if __name__ == "__main__":
    main()
