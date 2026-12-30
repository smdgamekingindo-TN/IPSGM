"""Direct Excel actions for the Qt management screens."""
from collections import defaultdict
from pathlib import Path

from ipsgm.app_settings import meet_level
from ipsgm.ui.qt_responsive import fit_dialog
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QDialog, QDialogButtonBox, QFormLayout, QFileDialog,
    QHBoxLayout, QMessageBox, QPushButton,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.meet_excel import review_student_rows, read_workbook, import_workbooks, write_workbook
from ipsgm.ui.qt_dropdown import Dropdown


def choose_student_format(parent):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Import Students")
    dialog.resize(350, 160)
    layout = QHBoxLayout(dialog)
    layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.setSpacing(18)
    formats = {"K": "Athletics and Games forms", "A": "One row per event"}
    for index, (code, hint) in enumerate(formats.items(), 1):
        button = QPushButton(code)
        button.setAccessibleName(f"{code} · {hint}")
        button.setToolTip(hint)
        button.setFixedSize(106, 60)
        button.setStyleSheet("""
            QPushButton { background: #1764d8; color: white; font-size: 22px;
                          font-weight: bold; border: none; border-radius: 12px; }
            QPushButton:hover, QPushButton:focus { background: #0d50bd; border: 2px solid #80baff; }
            QPushButton:pressed { background: #093986; }
        """)
        button.clicked.connect(lambda checked=False, choice=index: dialog.done(choice))
        layout.addWidget(button)
    result = dialog.exec()
    dialog.deleteLater()
    if result:
        import_excel(parent, "Students", list(formats)[result - 1])


def add_excel_actions(parent, layout, kind):
    for verb, handler in (("Import", import_excel), ("Export", export_excel)):
        button = QPushButton(f"{verb} {kind}")
        if verb == "Import":
            button.setObjectName("primaryButton")
        if kind == "Students" and verb == "Import":
            button.clicked.connect(lambda: choose_student_format(parent))
        else:
            button.clicked.connect(lambda checked=False, fn=handler: fn(parent, kind))
        if verb == "Export":
            button.setToolTip("Save visible rows to Excel. An empty list creates a blank template.")
        layout.addWidget(button)


def confirm_entries(parent, files, level):
    rows = [row for _, sheets in files for _, records in sheets for row in records]
    people = {(r["college_code"], r["pin_number"]) for r in rows}
    colleges = {code for code, pin in people}
    dialog = QDialog(parent)
    dialog.setWindowTitle("Review student import")
    dialog.resize(820, 460)
    layout = QVBoxLayout(dialog)
    def quantity(items, label):
        return f"{len(items):,} {label}" + ("" if len(items) == 1 else "s")

    heading = QLabel(f"{quantity(people, 'student')}   ·   {quantity(colleges, 'college')}")
    heading.setObjectName("pageTitle")
    layout.addWidget(heading)
    layout.addWidget(QLabel(f"{level}     ·     {quantity(rows, 'row')} from {quantity(files, 'workbook')}"))
    flagged = [r for r in rows if r.get("review")]
    preview = flagged + [r for r in rows if not r.get("review")][:max(0, 50-len(flagged))]
    table = QTableWidget(len(preview), 5)
    table.setHorizontalHeaderLabels(["College", "PIN", "Student", "Event", "Review"])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    for index, row in enumerate(preview):
        events = []
        for field in ("sports", "games"):
            value = row.get(field)
            if value:
                events.extend(value if isinstance(value, list) else [value])
        values = (f'{row["college_code"]} · {row["college_name"]}', row["pin_number"],
                  row["participant_name"], ", ".join(events), row.get("review") or "—")
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            table.setItem(index, col, item)
    layout.addWidget(table)
    table.resizeRowsToContents()
    prefix = f"Showing {len(preview)} of {len(rows)} rows. "
    if flagged:
        prefix += "Review flagged rows first. Different colleges stay separate. Repeated events are ignored. "
    help_text = QLabel(prefix + "Matching PINs in the same college share one student record. "
                       "New events are added without changing approval status.")
    help_text.setWordWrap(True)
    help_text.setObjectName("muted")
    layout.addWidget(help_text)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    submit = buttons.addButton("Import students", QDialogButtonBox.ButtonRole.AcceptRole)
    submit.setObjectName("primaryButton")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    fit_dialog(dialog)
    return dialog.exec() == QDialog.DialogCode.Accepted


def import_options(parent, kind):
    if kind == "Students":
        return "Boys", meet_level()
    if kind not in {"Students", "Staff"}:
        return None

    dialog = QDialog(parent)
    dialog.setWindowTitle(f"{kind} import options")
    dialog.setModal(True)
    form = QFormLayout(dialog)

    gender = Dropdown(dialog)
    gender.addItems(["Men", "Women"])
    level = QLabel(meet_level())
    form.addRow("Gender", gender)
    form.addRow("Meet Level", level)

    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        parent=dialog,
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    fit_dialog(dialog)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return gender.currentText(), meet_level()


def _resolve_name_conflict(parent, pin, existing_name, incoming_name):
    """Ask the operator which student name to keep when a PIN already exists."""
    dialog = QMessageBox(parent)
    dialog.setIcon(QMessageBox.Icon.Question)
    dialog.setWindowTitle("Name mismatch for existing PIN")
    dialog.setText(
        f"PIN {pin} already exists with a different name.\n"
        "Which name should be kept? Events from this file will be added to that student."
    )
    keep_btn = dialog.addButton(f"Keep: {existing_name}", QMessageBox.ButtonRole.AcceptRole)
    use_btn = dialog.addButton(f"Use: {incoming_name}", QMessageBox.ButtonRole.ActionRole)
    dialog.addButton("Skip", QMessageBox.ButtonRole.RejectRole)
    dialog.setDefaultButton(keep_btn)
    dialog.exec()
    clicked = dialog.clickedButton()
    if clicked == keep_btn:
        return "keep"
    if clicked == use_btn:
        return "use"
    return "skip"


def _resolve_student_name_conflicts(parent, db, files):
    """Prompt on same-PIN name differences so events are merged instead of skipped."""
    colleges = {
        str(r["college_code"]).upper(): int(r["id"])
        for r in db.execute("SELECT id, college_code FROM colleges WHERE is_active=1")
    }
    known = {}
    visited = []
    for _, sheets in files:
        for _, rows in sheets:
            for row in rows:
                if row.get("skip_conflict"):
                    continue
                code = str(row.get("college_code") or "").strip().upper()
                pin = str(row.get("pin_number") or "").strip().upper()
                incoming_name = " ".join(str(row.get("participant_name") or "").split())
                if not code or not pin or not incoming_name:
                    continue
                if (code, pin) in known:
                    existing_id, existing_name, existing_gender = known[(code, pin)]
                else:
                    cid = colleges.get(code)
                    if cid is None:
                        known[(code, pin)] = (None, incoming_name, row.get("gender"))
                        visited.append((code, pin, row))
                        continue
                    found = db.execute(
                        "SELECT id, participant_name, gender FROM students WHERE college_id=? AND pin_number=?",
                        (cid, pin),
                    ).fetchone()
                    if found is None:
                        known[(code, pin)] = (None, incoming_name, row.get("gender"))
                        visited.append((code, pin, row))
                        continue
                    existing_id = int(found["id"])
                    existing_name = " ".join(str(found["participant_name"] or "").split())
                    existing_gender = found["gender"]
                    known[(code, pin)] = (existing_id, existing_name, existing_gender)

                incoming_gender = str(row.get("gender") or "").strip().casefold()
                stored_gender = str(existing_gender or "").strip().casefold()
                if stored_gender and incoming_gender and stored_gender != incoming_gender:
                    visited.append((code, pin, row))
                    continue
                if existing_name.casefold() == incoming_name.casefold():
                    visited.append((code, pin, row))
                    continue

                choice = _resolve_name_conflict(parent, pin, existing_name, incoming_name)
                if choice == "skip":
                    row["skip_conflict"] = True
                    continue
                if choice == "keep":
                    row["participant_name"] = existing_name
                elif choice == "use":
                    if existing_id is not None:
                        db.execute(
                            "UPDATE students SET participant_name=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                            (incoming_name, existing_id),
                        )
                    known[(code, pin)] = (existing_id, incoming_name, existing_gender)
                    visited.append((code, pin, row))
                    for prev_code, prev_pin, prev_row in visited:
                        if prev_code == code and prev_pin == pin:
                            prev_row["participant_name"] = incoming_name
                    continue
                visited.append((code, pin, row))


def import_excel(parent, kind, student_format=None):
    options = import_options(parent, kind)
    if kind in {"Students", "Staff"} and options is None:
        return
    title = f"Import {kind}"
    if student_format:
        title += " · K — Select Athletics, Games or both" if student_format == "K" else " · A — One row per event"
    paths, _ = QFileDialog.getOpenFileNames(parent, title, "", "Excel workbooks (*.xlsx *.xlsm)")
    if not paths:
        return
    try:
        files = [(path, read_workbook(path, kind, student_format=student_format)) for path in paths]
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
        if kind == "Students":
            with get_connection() as db:
                review_student_rows(db, files)
            if not confirm_entries(parent, files, selected_level):
                return
        else:
            note = "Existing room numbers and bed assignments stay unchanged."
            if options:
                note = f"Meet level: {selected_level}. "
                note += ("Matching students gain any new events." if kind == "Students"
                         else "Existing staff are skipped.")
            if QMessageBox.question(parent, f"Import {kind}",
                                    f"Import {count} rows from {len(files)} workbook(s)?\n\n{note}") != QMessageBox.Yes:
                return
        with get_connection() as db:
            if kind == "Students":
                _resolve_student_name_conflicts(parent, db, files)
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
    summary = f"Added {added} new records."
    if kind == "Students":
        summary += f"\n{skipped-conflicts} existing or repeated student entries checked for new events."
    else:
        summary += f" Found {skipped} repeat rows."
    if conflicts:
        summary += f"\nSkipped {conflicts} conflicting entries."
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
    active_level = meet_level().upper()
    rows = []
    for i in range(table.rowCount()):
        if table.isRowHidden(i):
            continue
        sid = table.item(i, 0).data(Qt.ItemDataRole.UserRole)
        person = records[sid]
        prefix = [person["college_code"], person["college_name"]]
        if kind == "Students":
            rows.append(prefix + [text if (text := table.item(i, col).text()) != "—" else "" for col in range(table.columnCount()) if col != 2])
        else:
            rows.append(prefix + [person["full_name"], person["staff_code"], person["gender"],
                                  ", ".join(games[sid, active_level]),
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
