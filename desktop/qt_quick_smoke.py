"""Exercise the real QML scene against a disposable database."""
import os
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtWidgets import QPushButton, QMessageBox
from unittest.mock import patch
from PySide6.QtTest import QTest

from ipsgm.app_settings import save_app_settings
from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.ui.qt_app import create_application, StudentManagementDialog, StaffManagementDialog
from ipsgm.ui.qt_settings_dialog import QtSettingsDialog
from ipsgm.ui.quick_dashboard import QuickDashboard


def find_item(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        match = find_item(child, name)
        if match is not None:
            return match


def main():
    with TemporaryDirectory() as folder:
        os.environ["IPSGM_DATA_DIR"] = folder
        with get_connection() as db:
            run_migrations(db)
        app = create_application()
        window = QuickDashboard()
        window.show()
        view = window.view
        page = window.page

        def settle():
            assert window.thread_pool.waitForDone(10000)
            app.processEvents()
            QTest.qWait(100)

        def click(name, pos=None):
            target = find_item(page, name)
            point = pos or QPointF(target.width()/2, target.height()/2)
            QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, target.mapToScene(point).toPoint())
            app.processEvents()

        settle()
        assert window.dashboard_ready() and not window._visible
        for code, name in [("010", "Alpha"), ("020", "Beta")]:
            window.colleges.create_college(dict(college_code=code, name=name, student_strength=0))
        window.refresh_dashboard()
        settle()
        assert [row.code for row in window._visible] == ["010", "020"]
        click("directory", QPointF(42, 20))
        key = window._selected_id()
        assert key == window._visible[0].id
        click("sort1")
        assert window._visible[1].id == key == window._selected_id()
        window.refresh_dashboard()
        settle()
        assert window._selected_id() == key
        click("toggleRail")
        QTest.qWait(350)
        assert page.property("collapsed")
        window.resize(900, 620)
        window._settings_updated(save_app_settings(theme="dark", animations=False, meet_level="State"))
        settle()
        assert page.property("dark") and not page.property("motion")
        assert not view.grabWindow().isNull()
        view.requestActivate()
        app.processEvents()
        click("search")
        for digit in [Qt.Key_0, Qt.Key_2, Qt.Key_0]:
            QTest.keyClick(view, digit)
        QTest.qWait(250)
        assert [row.code for row in window._visible] == ["020"]
        assert not window._selected_id()
        window.reset_directory()
        assert len(window._visible) == 2
        with get_connection() as db:
            db.executemany("""INSERT INTO students (college_id, pin_number, participant_name)
                              VALUES (?, ?, ?)""", [(key, "PIN1", "Alan"), (key, "PIN2", "Ben")])
        click("students")
        students = window.findChild(StudentManagementDialog)
        assert students.isVisible() and not students.isModal()
        assert students.level.currentText() == "State"
        from ipsgm.ui.qt_dropdown import Dropdown
        picker = students.findChild(Dropdown, "studentColumns")
        assert tuple(picker.itemText(i) for i in range(picker.count())) == students.HEADERS
        students.resize(640, 430)
        settle()
        for column in ("Games", "PIN"):
            picker.activated.emit(picker.findText(column))
            settle()
        settle()
        QTest.mouseClick(students.roster, Qt.LeftButton, Qt.NoModifier, QPoint(48, 60))
        assert students.editor.isVisible() and students.pin.selectedText() == "PIN1"
        settle()
        from ipsgm.ui.qt_responsive import ScrollBody
        area = students.findChild(ScrollBody)
        assert area.horizontalScrollBar().maximum() == 0
        assert students.save_button.mapTo(area.viewport(), students.save_button.rect().bottomRight()).y() < area.viewport().height()
        students.name.setText("Draft")
        QTest.mouseClick(students.roster, Qt.LeftButton, Qt.ControlModifier, QPoint(48, 105))
        assert len(students._selected_ids()) == 2
        back = next(b for b in students.findChildren(QPushButton) if "Dashboard" in b.text())
        back.click()
        assert not students.isVisible()
        window.open_student_management()
        assert students.isVisible() and students.name.text() == "Draft"
        back.click()
        settings = QtSettingsDialog(window)
        settings.level.setCurrentText("Regional")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as confirm:
            settings._save()
            confirm.assert_called_once()
        settle()
        window.open_student_management()
        fresh = next(d for d in window.findChildren(StudentManagementDialog) if d.isVisible())
        assert fresh.level.currentText() == "Regional"
        fresh.close()
        window.open_staff_management()
        staff = window.findChild(StaffManagementDialog)
        staff.editor.toggle.click()
        assert staff.editor.height() > 0
        staff.close()
        settle()
        from ipsgm.ui.qt_event_selection_dialog import QtEventSelectionDialog
        from ipsgm.ui.qt_points_dialog import QtPointsEntryDialog
        from ipsgm.ui.qt_room_dialog import QtRoomAllocationDialog
        from ipsgm.ui.qt_workspace import prepare_workspace
        from PySide6.QtWidgets import QTableWidgetItem

        events = QtEventSelectionDialog(window)
        prepare_workspace(events)
        events.show()
        events.participant_type.setCurrentText("Staff")
        settle()
        scene = events.table.quick_view.scene
        assert scene.property("titles")[1] == "CFMS ID"
        assert scene.property("titles")[4:6] == ["College Code", "College Name"]
        assert scene.property("hiddenColumns") == [0]
        events.participant_type.setCurrentText("Students")
        events.event_type.setCurrentText("Sports")
        settle()
        assert scene.property("titles")[1] == "PIN"
        assert scene.property("titles")[3:5] == ["College Code", "College Name"]
        assert scene.property("hiddenColumns") == []
        events.close()

        for dialog, field, count in ((QtPointsEntryDialog(window), "participant_table", 2),
                                     (QtRoomAllocationDialog(window), "room_table", 1)):
            prepare_workspace(dialog)
            dialog.resize(800, 540)
            dialog.show()
            # Finish queued refreshes before seeding synthetic rows.
            settle()
            table = getattr(dialog, field)
            table.setRowCount(2)
            for row in range(2):
                for column in range(table.columnCount()):
                    table.setItem(row, column, QTableWidgetItem(str(row)))
            settle()
            QTest.mouseClick(table.quick_view, Qt.LeftButton, Qt.NoModifier, QPoint(38, 60))
            QTest.mouseClick(table.quick_view, Qt.LeftButton, Qt.ControlModifier, QPoint(38, 105))
            assert len(table.selectionModel().selectedRows()) == count
            dialog.close()
        from ipsgm.ui.qt_money_dialog import QtMoneyCalculatorDialog
        from ipsgm.ui.qt_receipts import ReceiptHistory
        from ipsgm.ui.qt_chest import ChestNumberAllocatorDialog
        from ipsgm.ui.qt_workspace import fit_dialog

        fees = QtMoneyCalculatorDialog(window)
        prepare_workspace(fees)
        fees.show()
        history = ReceiptHistory(fees)
        fit_dialog(history)
        history.toggle_details(True)
        history.show()
        fees.people = {"STUDENT-1": {"due": 10000, "paid": 10000},
                       "STUDENT-2": {"due": 10000, "paid": 0}}
        for dialog in (fees, history):
            table = dialog.table
            table.setRowCount(2)
            for row, key in enumerate(fees.people):
                for column in range(table.columnCount()):
                    table.setItem(row, column, QTableWidgetItem(key if not column else "Test"))
                table.item(row, 0).setData(Qt.UserRole, key)
            settle()
            dialog.search.setText("missing")
            settle()
            dialog.search.setText("STUDENT-2")
            settle()
            QTest.mouseClick(table.quick_view, Qt.LeftButton, Qt.NoModifier, QPoint(38, 60))
            assert [idx.row() for idx in table.selectionModel().selectedRows()] == [1]
        assert fees.collect_button.isEnabled() and not fees.reverse_button.isEnabled()
        assert history.save.isEnabled()
        history.close()
        fees.close()

        chest = ChestNumberAllocatorDialog(window)
        prepare_workspace(chest)
        chest.show()
        chest.records = [dict(id=i, state=state, college=1, search="demo",
                              values=("PIN", "Student", "College", "100 Metres", "—", state))
                         for i, state in enumerate(("Ready", "Payment due"))]
        chest.reset_filters()
        settle()
        chest.select_ready.click()
        assert chest.selected_ready() == [0]
        assert chest.table.quick_view.isVisible() and not chest.table.isVisible()
        chest.close()
        window.close()


if __name__ == "__main__":
    main()
