"""Direct Excel actions for the Qt management screens."""
from collections import defaultdict
from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFileDialog,
    QMessageBox, QPushButton,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.meet_excel import read_workbook, import_workbooks, write_workbook


def add_excel_actions(parent, layout, kind):
    for verb, handler in (("Import", import_excel), ("Export", export_excel)):
        button = QPushButton(f"{verb} {kind}")
        button.clicked.connect(lambda checked=False, fn=handler: fn(parent, kind))
        if verb == "Export":
            button.setToolTip("Save visible rows to Excel. An empty list creates a blank template.")
        layout.addWidget(button)


def import_options(parent, kind):
    """Collect the legacy gender and meet-level choices for participant imports."""
    if kind not in {"Students", "Staff"}:
        return None

    dialog = QDialog(parent)
    dialog.setWindowTitle(f"{kind} import options")
    dialog.setModal(True)
    form = QFormLayout(dialog)

    gender = QComboBox(dialog)
    gender.addItems(["Boys", "Girls"] if kind == "Students" else ["Men", "Women"])
    level = QComboBox(dialog)
    level.addItems(["Regional", "State"])
    form.addRow("Gender", gender)
    form.addRow("Meet Level", level)

    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        parent=dialog,
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return gender.currentText(), level.currentText()


def import_excel(parent, kind):
    options = import_options(parent, kind)
    if kind in {"Students", "Staff"} and options is None:
        return
    paths, _ = QFileDialog.getOpenFileNames(parent, f"Import {kind}", "", "Excel workbooks (*.xlsx *.xlsm)")
    if not paths:
        return
    try:
        files = [(path, read_workbook(path, kind)) for path in paths]
        if options:
            selected_gender, selected_level = options
            gender_value = "Male" if selected_gender in {"Boys", "Men"} else "Female"
            for _, sheets in files:
                for _, rows in sheets:
                    for row in rows:
                        row["gender"] = gender_value
                        if kind == "Staff":
                            row["games"], row["state"] = (
                                (row.get("games", ""), "") if selected_level == "Regional"
                                else ("", row.get("games", ""))
                            )
        count = sum(len(rows) for _, sheets in files for _, rows in sheets)
        note = {
            "Students": f"Gender: {selected_gender}. Meet level: {selected_level}. Matching PINs and names keep their existing records and gain any new events.",
            "Staff": f"Gender: {selected_gender}. Meet level: {selected_level}. Existing staff are skipped.",
            "Rooms": "Existing room numbers and bed assignments stay unchanged.",
        }[kind]
        if QMessageBox.question(parent, f"Import {kind}", f"Import {count} rows from {len(files)} workbook(s)?\n\n{note}") != QMessageBox.Yes:
            return
        with get_connection() as db:
            added, skipped, conflicts, unmatched, pending_details = import_workbooks(db, kind, files)
    except Exception as exc:
        QMessageBox.warning(parent, "Import cancelled", f"No records were saved.\n\n{exc}")
        return

    if kind == "Rooms":
        parent.refresh()
    else:
        colleges = CollegeService().list_colleges()
        parent.college_ids = {f'{r["college_code"]} · {r["name"]}': r["id"] for r in colleges}
        with QSignalBlocker(parent.college_filter), QSignalBlocker(parent.approval_filter), QSignalBlocker(parent.search):
            parent.college_filter.clear()
            parent.college_filter.addItems(["All Colleges", *parent.college_ids])
            parent.approval_filter.setCurrentIndex(0)
            parent.search.clear()
        parent.college.clear()
        parent.college.addItems(list(parent.college_ids))
        parent.college.setCurrentIndex(-1)
        parent.clear_form()
        if kind == "Students":
            parent.refresh_students()
        else:
            parent.refresh_staff()
    summary = f"Added {added} new records. Found {skipped} repeat rows."
    if conflicts:
        summary += f"\nSkipped {conflicts} PINs with different names or genders."
    if unmatched:
        summary += f"\n{unmatched} event choices need review in Students."
        for detail in pending_details[:20]:
            summary += (
                f"\nPENDING · {detail.get('participant_name')} ({detail.get('pin_number')})"
                f" · {detail.get('source_event_name')}: {detail.get('reason')}"
            )
        if len(pending_details) > 20:
            summary += f"\n…and {len(pending_details) - 20} more pending event choices."
    QMessageBox.information(parent, f"{kind} imported", summary)


def visible_rows(parent, kind):
    if kind == "Rooms":
        table = parent.room_table
        return [[table.item(i, 0).text(), int(table.item(i, 3).text()), table.item(i, 2).text()]
                for i in range(table.rowCount())]
    table = parent.table
    games = defaultdict(list)
    with get_connection() as db:
        source = "staff_members" if kind == "Staff" else "students"
        records = {row["id"]: row for row in db.execute(
            f"SELECT p.*, c.college_code, c.name AS college_name FROM {source} p JOIN colleges c ON c.id=p.college_id"
        )}
        if kind == "Staff":
            for row in db.execute("""SELECT a.staff_id, cl.code, e.event_name FROM staff_event_assignments a
                                   JOIN competition_levels cl ON cl.id=a.competition_level_id
                                   JOIN staff_events e ON e.id=a.staff_event_id ORDER BY e.event_name"""):
                games[row["staff_id"], row["code"]].append(row["event_name"])
    rows = []
    for i in range(table.rowCount()):
        if table.isRowHidden(i):
            continue
        sid = table.item(i, 0).data(Qt.ItemDataRole.UserRole)
        person = records[sid]
        prefix = [person["college_code"], person["college_name"]]
        if kind == "Students":
            rows.append(prefix + [text if (text := table.item(i, col).text()) != "—" else "" for col in (0, 1, 3, 4, 5, 6)])
        else:
            rows.append(prefix + [person["full_name"], person["staff_code"], person["gender"],
                                  ", ".join(games[sid, "REGIONAL"]), ", ".join(games[sid, "STATE"]),
                                  person["approval_status"]])
    return rows


def export_excel(parent, kind):
    path, _ = QFileDialog.getSaveFileName(parent, f"Export {kind}", f"IPSGM_{kind}.xlsx", "Excel workbook (*.xlsx)")
    if path:
        try:
            rows = visible_rows(parent, kind)
            write_workbook(Path(path).with_suffix(".xlsx"), kind, rows)
            QMessageBox.information(parent, "Export complete", f"Saved {len(rows)} rows." if rows else "Saved a blank Excel template.")
        except Exception as exc:
            QMessageBox.warning(parent, "Export failed", str(exc))
