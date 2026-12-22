"""PySide6 Excel import workflow; reuses IPSGM's existing parser and domain services."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from ipsgm.database.connection import get_connection
from ipsgm.repositories.college_repository import CollegeRepository
from ipsgm.services.college_service import CollegeService
from ipsgm.services.event_points_service import EventPointsService
from ipsgm.services.local_mapping_assistant import LocalMappingAssistant
from ipsgm.services.participant_data_validator import ParticipantDataValidator
from ipsgm.services.participant_import_service import ParticipantImportService
from ipsgm.services.participant_workbook_parser import ParticipantWorkbookParser
from ipsgm.services.room_allocation_service import RoomAllocationService, ensure_default_host_college
from ipsgm.services.staff_service import StaffService


DATASETS = {
    "Colleges": ("colleges", ("college_code", "name", "district", "student_strength", "contact_person", "contact_phone")),
    "Students": ("students", ("college_code", "college_name", "district", "pin_number", "participant_name", "gender", "date_of_birth", "year_or_branch", "sports", "games", "mobile", "regular_student", "industrial_training", "industrial_training_in_academic_schedule")),
    "Staff": ("staff", ("college_code", "college_name", "district", "full_name", "staff_code", "gender", "designation", "mobile", "date_of_birth", "staff_category", "games")),
    "Rooms": ("rooms", ("room_number", "capacity", "room_type")),
    "Points": ("points", ("college_code", "college_name", "pin_number", "event_name", "score")),
}
REQUIRED = {
    "colleges": {"college_code", "name"},
    "students": {"pin_number", "participant_name"},
    "staff": {"full_name"},
    "rooms": {"room_number", "capacity"},
    "points": {"college_code", "pin_number", "event_name", "score"},
}


class QtImportDialog(QDialog):
    """Single-workbook, single-dataset import with editable header mapping and preview."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("IPSGM · Import Centre")
        self.resize(1180, 820)
        self.setMinimumSize(850, 600)
        self.parser = ParticipantWorkbookParser()
        self.path: str | None = None
        self.inspection: dict[str, Any] | None = None
        self.mapping_controls: dict[int, QComboBox] = {}
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        self.title = title = QLabel("Import from Excel")
        title.setObjectName("sectionTitle")
        root.addWidget(title)
        root.addWidget(QLabel(
            "Choose a data type and Excel workbook. Select the worksheet, adjust its header row, "
            "review the suggested column mapping and preview before importing."
        ))

        self.options = form = QFormLayout()
        self.dataset = QComboBox()
        self.dataset.addItems(DATASETS)
        self.dataset.currentTextChanged.connect(self._dataset_changed)
        form.addRow("Import type", self.dataset)
        form.setRowVisible(self.dataset, False)

        self.level = QComboBox()
        self.level.addItems(["REGIONAL", "STATE"])
        form.addRow("Competition level", self.level)

        self.room_mode = QComboBox()
        self.room_mode.addItems(["MIXED", "SEPARATE"])
        form.addRow("Room allocation mode", self.room_mode)

        self.default_college = QComboBox()
        self.default_college.addItem("— Use college details from workbook —", None)
        self.college_labels: dict[str, int] = {}
        for row in CollegeService().list_colleges():
            label = f'{row["college_code"]} · {row["name"]}'
            self.default_college.addItem(label, int(row["id"]))
            self.college_labels[label] = int(row["id"])
        form.addRow("Default college (optional)", self.default_college)
        root.addLayout(form)

        file_row = QHBoxLayout()
        self.file_label = QLabel("No workbook selected")
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        browse = QPushButton("Choose Excel file")
        browse.clicked.connect(self.choose_file)
        file_row.addWidget(self.file_label, 1)
        file_row.addWidget(browse)
        root.addLayout(file_row)

        sheet_row = QHBoxLayout()
        self.sheet = QComboBox()
        self.sheet.currentTextChanged.connect(self._select_sheet)
        self.header_row = QLineEdit()
        self.header_row.setMaximumWidth(90)
        self.header_row.setPlaceholderText("Header row")
        map_button = QPushButton("Load / Refresh Mapping")
        map_button.clicked.connect(self.load_mapping)
        sheet_row.addWidget(QLabel("Worksheet"))
        sheet_row.addWidget(self.sheet, 1)
        sheet_row.addWidget(QLabel("Header row"))
        sheet_row.addWidget(self.header_row)
        sheet_row.addWidget(map_button)
        root.addLayout(sheet_row)

        root.addWidget(QLabel("Column mapping — set unused columns to Skip."))
        self.mapping_table = QTableWidget(0, 3)
        self.mapping_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.mapping_table.setColumnWidth(0, 205)
        self.mapping_table.setColumnWidth(1, 260)
        self.mapping_table.verticalHeader().setDefaultSectionSize(40)
        self.mapping_table.setHorizontalHeaderLabels(["Excel column", "Map to IPSGM field", "Sample"])
        self.mapping_table.horizontalHeader().setStretchLastSection(True)
        self.mapping_table.setAlternatingRowColors(True)
        root.addWidget(self.mapping_table, 2)

        root.addWidget(QLabel("Data preview (first 8 records)"))
        self.preview = QTableWidget(0, 0)
        self.preview.setAlternatingRowColors(True)
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        root.addWidget(self.preview, 2)

        actions = QHBoxLayout()
        self.status = QLabel("Select an .xlsx or .xlsm workbook.")
        self.status.setWordWrap(True)
        self.import_button = QPushButton("Validate & Import")
        self.import_button.setObjectName("primaryButton")
        self.import_button.setEnabled(False)
        self.import_button.clicked.connect(self.import_records)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        actions.addWidget(self.status, 1)
        actions.addWidget(self.import_button)
        actions.addWidget(close)
        root.addLayout(actions)
        self.room_mode.currentIndexChanged.connect(self.update_readiness)
        self.default_college.currentIndexChanged.connect(self.update_readiness)
        self.header_row.textEdited.connect(self.header_changed)
        self._dataset_changed(self.dataset.currentText())

    def _dataset_changed(self, _value):
        kind = DATASETS[self.dataset.currentText()][0]
        self.title.setText(f"Import {kind} from Excel")
        self.options.setRowVisible(self.level, kind in {"staff", "rooms"})
        self.options.setRowVisible(self.room_mode, kind == "rooms")
        self.options.setRowVisible(self.default_college, kind in {"students", "staff", "points"})
        self.import_button.setEnabled(False)
        if self.inspection:
            self.load_mapping()

    def header_changed(self):
        self.import_button.setEnabled(False)
        self.status.setText("Click Load / Refresh Mapping to use the new header row.")

    def update_readiness(self):
        if not self.inspection:
            return
        if self.header_row.isModified():
            self.header_changed()
            return
        kind = DATASETS[self.dataset.currentText()][0]
        fields = [picker.currentData() for picker in self.mapping_controls.values() if picker.currentData()]
        required = REQUIRED[kind] - {"college_code"} if kind == "points" else set(REQUIRED[kind])
        if kind == "rooms" and self.room_mode.currentText() == "SEPARATE":
            required.add("room_type")
        missing = sorted(required - set(fields))
        problems = []
        if missing:
            problems.append("Choose columns for " + ", ".join(key.replace("_", " ") for key in missing) + ".")
        if kind in {"students", "staff", "points"} and not self._default_college_id() and not (
            {"college_name", "college_code"} & set(fields)
        ):
            problems.append("Map a college code or name, or choose a default college.")
        if len(fields) != len(set(fields)):
            problems.append("Each field can only be used once. Skip duplicate columns.")
        sheet = next(item for item in self.inspection["sheets"] if item["sheet"] == self.sheet.currentText())
        count = len(sheet.get("source_rows", []))
        if not count:
            problems.append("No data rows found. Check the worksheet and header row.")
        self.status.setText(" ".join(problems) or f"{count} rows found. Check the preview before importing.")
        self.import_button.setEnabled(not problems)

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose IPSGM Excel workbook", "", "Excel workbooks (*.xlsx *.xlsm)"
        )
        if not path:
            return
        try:
            result = self.parser.inspect(path)
            self.path = path
            self.inspection = result
            self.file_label.setText(Path(path).name)
            self.sheet.blockSignals(True)
            self.sheet.clear()
            for item in result["sheets"]:
                self.sheet.addItem(item["sheet"])
            self.sheet.blockSignals(False)
            self._select_sheet(self.sheet.currentText())
        except Exception as exc:
            QMessageBox.critical(self, "Workbook inspection failed", str(exc))

    def _select_sheet(self, _name):
        if self.inspection:
            self.header_row.clear()
            self.load_mapping()

    def load_mapping(self):
        if not self.inspection or not self.path:
            return
        name = self.sheet.currentText()
        sheet = next((item for item in self.inspection["sheets"] if item["sheet"] == name), None)
        if sheet is None:
            return
        try:
            row_number = int(self.header_row.text().strip() or sheet.get("header_row") or 1)
            if row_number != sheet.get("header_row"):
                self.inspection = self.parser.inspect(
                    self.path, header_row_overrides={name: row_number}
                )
                sheet = next(item for item in self.inspection["sheets"] if item["sheet"] == name)
            self.header_row.setText(str(sheet.get("header_row") or row_number))
            self.header_row.setModified(False)
            self.mapping_controls = {}
            columns = list(sheet.get("source_columns", []))
            while columns and not columns[-1].get("header"):
                columns.pop()
            kind = DATASETS[self.dataset.currentText()][0]
            suggested = LocalMappingAssistant._fallback_sheet_analysis(
                columns, dataset_type=kind
            )
            suggested_by_index = {
                int(item["index"]): str(item["target_field"])
                for item in suggested.get("mappings", [])
            }
            fields = DATASETS[self.dataset.currentText()][1]
            self.mapping_table.setRowCount(len(columns))
            for row_index, column in enumerate(columns):
                index = int(column["index"])
                header = str(column.get("header") or f"Column {index + 1}")
                self.mapping_table.setItem(row_index, 0, QTableWidgetItem(header))
                picker = QComboBox()
                picker.addItem("Skip", "")
                for field in fields:
                    picker.addItem(field.replace("_", " ").title(), field)
                selected = suggested_by_index.get(index, "")
                selected_index = picker.findData(selected)
                picker.setCurrentIndex(selected_index if selected_index >= 0 else 0)
                self.mapping_table.setCellWidget(row_index, 1, picker)
                self.mapping_controls[index] = picker
                picker.currentIndexChanged.connect(self.update_readiness)
                sample = next(
                    (str(values[index]) for values in sheet.get("source_rows", [])
                     if index < len(values) and values[index] not in (None, "")),
                    "",
                )
                self.mapping_table.setItem(row_index, 2, QTableWidgetItem(sample[:160]))
            self._render_preview({**sheet, "source_columns": columns})
            self.update_readiness()
        except Exception as exc:
            self.import_button.setEnabled(False)
            QMessageBox.warning(self, "Header / mapping error", str(exc))

    def _render_preview(self, sheet):
        headers = [str(column.get("header") or "") for column in sheet.get("source_columns", [])]
        rows = sheet.get("source_rows", [])[:8]
        self.preview.setColumnCount(len(headers))
        self.preview.setHorizontalHeaderLabels(headers)
        self.preview.setRowCount(len(rows))
        for r, values in enumerate(rows):
            for c, value in enumerate(values[:len(headers)]):
                self.preview.setItem(r, c, QTableWidgetItem("" if value is None else str(value)))
        self.preview.resizeColumnsToContents()

    def _mapped_records(self, sheet):
        mapping = {index: picker.currentData() for index, picker in self.mapping_controls.items()}
        used = [field for field in mapping.values() if field]
        duplicates = sorted({field for field in used if used.count(field) > 1})
        if duplicates:
            raise ValueError("A target field is mapped more than once: " + ", ".join(duplicates))
        records = []
        for values in sheet.get("source_rows", []):
            record = {}
            for index, field in mapping.items():
                if field and index < len(values):
                    value = values[index]
                    if value is not None and str(value).strip():
                        record[field] = value
            if record:
                records.append(record)
        return records

    def _resolve_college(self, connection, code=None, name=None, create_if_missing=False, district=None):
        code = str(code or "").strip()
        name = " ".join(str(name or "").split())
        row = None
        if code:
            row = connection.execute(
                "SELECT id, college_code, name FROM colleges WHERE upper(trim(college_code))=upper(?) AND is_active=1",
                (code,),
            ).fetchone()
        if row and name and " ".join(str(row["name"]).split()).casefold() != name.casefold():
            raise ValueError(f"College Code '{code}' belongs to '{row['name']}', not '{name}'.")
        if row:
            return row
        if name:
            matches = connection.execute(
                "SELECT id, college_code, name FROM colleges WHERE lower(trim(name))=lower(?) AND is_active=1",
                (name,),
            ).fetchall()
            if len(matches) > 1:
                raise ValueError(f"College Name '{name}' matches multiple colleges. Add College Code.")
            if matches:
                if code and str(matches[0]["college_code"]).casefold() != code.casefold():
                    raise ValueError(f"College Name '{name}' belongs to a different college code.")
                return matches[0]
        if create_if_missing and code and name:
            college_id = CollegeRepository(connection).create({
                "college_code": code.upper(), "name": name,
                "district": str(district).strip() if district else None,
                "address": None, "contact_person": None, "contact_phone": None,
                "contact_email": None, "student_strength": None,
            })
            return connection.execute(
                "SELECT id, college_code, name FROM colleges WHERE id=?", (college_id,)
            ).fetchone()
        return None

    def _default_college_id(self):
        value = self.default_college.currentData()
        return int(value) if value is not None else None

    def _import_colleges(self, records):
        imported = skipped = 0
        service = CollegeService()
        for row_number, row in enumerate(records, start=2):
            code, name = row.get("college_code"), row.get("name")
            if not code or not name:
                raise ValueError(f"Row {row_number}: College Code and College Name are required.")
            existing = service.list_colleges(str(code).strip())
            if any(str(item["college_code"]).casefold() == str(code).strip().casefold() for item in existing):
                skipped += 1
                continue
            service.create_college({
                "college_code": str(code).strip(), "name": str(name).strip(),
                "district": row.get("district"), "student_strength": row.get("student_strength"),
                "contact_person": row.get("contact_person"), "contact_phone": row.get("contact_phone"),
            })
            imported += 1
        return {"imported": imported, "skipped": skipped}

    def _import_students(self, records, source_sheet):
        default_id = self._default_college_id()
        validator = ParticipantDataValidator()
        prepared = []
        with get_connection() as connection:
            for number, source in enumerate(records, start=2):
                row = dict(source)
                college = self._resolve_college(
                    connection, row.get("college_code"), row.get("college_name"),
                    create_if_missing=True, district=row.get("district"),
                )
                if college is None and default_id:
                    college = connection.execute(
                        "SELECT id, college_code, name FROM colleges WHERE id=? AND is_active=1",
                        (default_id,),
                    ).fetchone()
                if college is None:
                    raise ValueError(
                        f"Row {number}: College Name or College Code is missing. Map a college column or choose a default college."
                    )
                row["college_code"], row["college_name"] = college["college_code"], college["name"]
                prepared.append(row)
            checked = validator.validate(prepared)
            grouped: dict[int, list[dict[str, Any]]] = {}
            invalid_by_college: dict[int, int] = {}
            for item in checked["records"]:
                row = item["record"]
                college = self._resolve_college(connection, row.get("college_code"), row.get("college_name"))
                college_id = int(college["id"])
                if item["errors"]:
                    invalid_by_college[college_id] = invalid_by_college.get(college_id, 0) + 1
                else:
                    grouped.setdefault(college_id, []).append(row)
            importer = ParticipantImportService(connection)
            results = [
                importer.import_records(
                    college_id=college_id, source_file=Path(self.path).name,
                    source_sheet=source_sheet, records=group,
                    invalid_count=invalid_by_college.get(college_id, 0),
                )
                for college_id, group in grouped.items()
            ]
        return {
            "inserted": sum(result["inserted"] for result in results),
            "duplicates": sum(len(result["duplicates"]) for result in results),
            "invalid": checked["summary"]["invalid"],
        }

    def _import_staff(self, records):
        default_id = self._default_college_id()
        imported = skipped = 0
        level = self.level.currentText()
        with get_connection() as connection:
            service = StaffService(connection)
            for number, row in enumerate(records, start=2):
                college = self._resolve_college(
                    connection, row.get("college_code"), row.get("college_name"),
                    create_if_missing=True, district=row.get("district"),
                )
                if college is None and default_id:
                    college = connection.execute(
                        "SELECT id, college_code, name FROM colleges WHERE id=? AND is_active=1",
                        (default_id,),
                    ).fetchone()
                if college is None:
                    raise ValueError(f"Row {number}: map College Code/Name or select a default college.")
                name = str(row.get("full_name") or "").strip()
                if not name:
                    raise ValueError(f"Row {number}: Staff Name is required.")
                staff_code = str(row.get("staff_code") or "").strip() or None
                if staff_code and connection.execute(
                    "SELECT id FROM staff_members WHERE college_id=? AND staff_code=? AND is_active=1",
                    (int(college["id"]), staff_code),
                ).fetchone():
                    skipped += 1
                    continue
                category = str(row.get("staff_category") or "PARTICIPATING_FACULTY").strip().upper().replace(" ", "_")
                if category in {"FACULTY", "PARTICIPATING"}:
                    category = "PARTICIPATING_FACULTY"
                elif category not in {"PARTICIPATING_FACULTY", "OFFICIATING"}:
                    category = "OFFICIATING"
                raw_gender = str(row.get("gender") or "").strip().casefold()
                gender = {"m": "Male", "male": "Male", "men": "Male", "boy": "Male",
                          "f": "Female", "female": "Female", "women": "Female", "girl": "Female",
                          "other": "Other"}.get(raw_gender)
                if raw_gender and gender is None:
                    raise ValueError(f"Row {number}: Gender must be Male, Female or Other.")
                staff_id = service.create_staff(
                    college_id=int(college["id"]), full_name=name, staff_code=staff_code,
                    gender=gender, designation=str(row.get("designation") or "") or None,
                    mobile=str(row.get("mobile") or "") or None,
                    date_of_birth=str(row.get("date_of_birth") or "") or None,
                    staff_category=category,
                )
                games = row.get("games")
                if games and category == "PARTICIPATING_FACULTY":
                    levels = {str(item["code"]).upper(): int(item["id"])
                              for item in connection.execute("SELECT id, code FROM competition_levels").fetchall()}
                    if level not in levels:
                        raise ValueError(f"Row {number}: {level.title()} competition level is not configured.")
                    seen = set()
                    for token in service.split_staff_game_labels(games):
                        matches = service.find_staff_events(token, gender)
                        if not matches:
                            raise ValueError(f"Row {number}: '{token}' is not an official staff game for {gender or 'the selected gender'}.")
                        for event in matches:
                            event_id = int(event["id"])
                            if event_id not in seen:
                                service.assign_event(staff_id=staff_id, staff_event_id=event_id, competition_level=level)
                                seen.add(event_id)
                imported += 1
        return {"imported": imported, "skipped": skipped}

    def _import_rooms(self, records):
        mode = self.room_mode.currentText()
        level = self.level.currentText()
        imported = skipped = 0
        host_ids = set()
        with get_connection() as connection:
            service = RoomAllocationService(connection)
            host_id = ensure_default_host_college(connection)
            for number, row in enumerate(records, start=2):
                room_number, capacity = row.get("room_number"), row.get("capacity")
                if not room_number or capacity is None:
                    raise ValueError(f"Row {number}: Room Number and Capacity are required.")
                room_type = "MIXED"
                if mode == "SEPARATE":
                    room_type = str(row.get("room_type") or "").strip().upper()
                    if room_type not in {"STUDENT", "STAFF"}:
                        raise ValueError(f"Row {number}: Separate mode requires Room Type STUDENT or STAFF.")
                duplicate = connection.execute(
                    "SELECT id FROM accommodation_rooms WHERE host_college_id=? AND lower(room_number)=lower(?) AND is_active=1",
                    (host_id, str(room_number).strip()),
                ).fetchone()
                if duplicate:
                    skipped += 1
                    host_ids.add(host_id)
                    continue
                service.create_room(
                    host_college_id=host_id, room_number=str(room_number),
                    student_capacity=int(capacity), room_type=room_type,
                )
                imported += 1
                host_ids.add(host_id)
            allocations = []
            colleges = connection.execute(
                """SELECT c.id,
                    (SELECT COUNT(*) FROM students s WHERE s.college_id=c.id AND s.is_active=1) AS students,
                    (SELECT COUNT(*) FROM staff_members f WHERE f.college_id=c.id AND f.is_active=1) AS staff
                    FROM colleges c WHERE c.is_active=1 ORDER BY c.college_code"""
            ).fetchall()
            for college in colleges:
                if int(college["id"]) == host_id or int(college["students"]) + int(college["staff"]) == 0:
                    continue
                outcome = None
                for room_host_id in sorted(host_ids):
                    outcome = service.allocate_college(
                        host_college_id=room_host_id,
                        participant_college_id=int(college["id"]),
                        competition_level=level, allocation_mode=mode,
                    )
                    if outcome["remaining_students"] == 0:
                        break
                if outcome:
                    allocations.append(
                        f'{college["id"]}: {outcome["total_allocated_students"]} allocated, '
                        f'{outcome["remaining_students"]} unallocated'
                    )
        return {"imported": imported, "skipped": skipped, "allocation_mode": mode,
                "competition_level": level, "allocation_summary": allocations}

    def _import_points(self, records):
        imported = 0
        default_id = self._default_college_id()
        with get_connection() as connection:
            service = EventPointsService(connection)
            for number, row in enumerate(records, start=2):
                college = self._resolve_college(connection, row.get("college_code"), row.get("college_name"))
                if college is None and default_id:
                    college = connection.execute(
                        "SELECT id, college_code, name FROM colleges WHERE id=? AND is_active=1",
                        (default_id,),
                    ).fetchone()
                if college is None:
                    raise ValueError(f"Row {number}: College Code/Name is missing or unknown.")
                pin, event, score = row.get("pin_number"), row.get("event_name"), row.get("score")
                if not all(value is not None for value in (pin, event, score)):
                    raise ValueError(f"Row {number}: PIN, Event Name and Score are required.")
                assignment = connection.execute(
                    """SELECT a.id FROM event_assignments a
                    JOIN students s ON s.id=a.student_id JOIN events e ON e.id=a.event_id
                    WHERE s.college_id=? AND upper(s.pin_number)=upper(?)
                    AND lower(e.event_name)=lower(?) AND a.is_active=1 AND s.is_active=1""",
                    (int(college["id"]), str(pin).strip(), str(event).strip()),
                ).fetchone()
                if assignment is None:
                    raise ValueError(f"Row {number}: No active event assignment for PIN {pin}, event '{event}'.")
                service.record_score(assignment_id=int(assignment["id"]), points=score)
                imported += 1
        return {"imported": imported, "skipped": 0}

    def import_records(self):
        if not self.path or not self.inspection:
            QMessageBox.warning(self, "Choose a workbook", "Select an Excel workbook first.")
            return
        sheet_name = self.sheet.currentText()
        sheet = next((item for item in self.inspection["sheets"] if item["sheet"] == sheet_name), None)
        if not sheet or not sheet.get("source_columns"):
            QMessageBox.warning(self, "No usable table", "The selected worksheet has no usable header row.")
            return
        kind = DATASETS[self.dataset.currentText()][0]
        try:
            records = self._mapped_records(sheet)
            mapped_fields = {field for row in records for field in row}
            missing = REQUIRED[kind] - mapped_fields
            if kind == "points":
                missing.discard("college_code")
            if kind in {"students", "staff", "points"}:
                has_college = bool({"college_code", "college_name"} & mapped_fields) or self._default_college_id() is not None
                if not has_college:
                    raise ValueError("Map College Code or College Name, or choose a default college.")
            if missing or not records:
                raise ValueError(
                    "Missing required mapped fields: " + (", ".join(sorted(missing)) if missing else "no data rows")
                )
            if QMessageBox.question(
                self, "Confirm import",
                f"Import {len(records)} record(s) from '{sheet_name}' as {self.dataset.currentText()}?\n\n"
                "Existing records may be skipped as duplicates. The import cannot be automatically undone.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) != QMessageBox.StandardButton.Yes:
                return
            self.import_button.setEnabled(False)
            if kind == "colleges":
                result = self._import_colleges(records)
            elif kind == "students":
                result = self._import_students(records, sheet_name)
            elif kind == "staff":
                result = self._import_staff(records)
            elif kind == "rooms":
                result = self._import_rooms(records)
            else:
                result = self._import_points(records)
            inserted = result.get("imported", result.get("inserted", 0))
            skipped = result.get("skipped", result.get("duplicates", 0))
            details = f"Imported: {inserted}\nSkipped / duplicates: {skipped}"
            if "invalid" in result:
                details += f"\nInvalid student rows: {result['invalid']}"
            if result.get("allocation_summary"):
                details += "\n\nRoom allocation:\n" + "\n".join(result["allocation_summary"][:15])
            QMessageBox.information(self, "Import completed", details)
            self.status.setText(f"Completed: {details.replace(chr(10), ' · ')}")
            self.accept()
        except ValueError as exc:
            self.import_button.setEnabled(True)
            QMessageBox.warning(self, "Import validation failed", str(exc))
        except Exception as exc:
            self.import_button.setEnabled(True)
            QMessageBox.critical(self, "Import failed", str(exc))
