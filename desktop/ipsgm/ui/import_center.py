from __future__ import annotations

import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

import customtkinter as ctk

from ipsgm.ui.window_utils import fit_window
from openpyxl import load_workbook

from ipsgm.config import get_data_dir
from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.staff_service import StaffService
from ipsgm.services.room_allocation_service import RoomAllocationService, ensure_default_host_college
from ipsgm.services.event_points_service import EventPointsService
from ipsgm.ui.all_in_one_import import AllInOneWorkbookWindow


IMPORT_TYPES = (
    ("Colleges", "Import college master records", "college"),
    ("Students", "Import student PINs and participant details", "student"),
    ("Staff", "Import participating faculty and officiating staff", "staff"),
    ("Rooms", "Import room inventory and automatically allocate participants", "room"),
)


def _read_sheet(path: str):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
        if len(rows) < 2:
            raise ValueError("The selected Excel file has a header row but no data rows.")
        headers = [str(value or "").strip().casefold() for value in rows[0]]
        if not any(headers):
            raise ValueError("The first row must contain column headers.")
        records = []
        for row_number, row in enumerate(rows[1:], start=2):
            if not any(value is not None and str(value).strip() for value in row):
                continue
            records.append({headers[i]: row[i] if i < len(row) else None for i in range(len(headers)) if headers[i]})
        if not records:
            raise ValueError("No non-empty data rows were found.")
        return sheet.title, headers, records
    finally:
        workbook.close()


def _value(record, *names):
    # Accept both human-readable headers and canonical snake_case mapping keys.
    for name in names:
        key = name.casefold()
        for candidate in (key, key.replace(" ", "_"), key.replace("_", " ")):
            if candidate in record and record[candidate] not in (None, ""):
                return record[candidate]
    return None


class ImportCenterWindow(ctk.CTkToplevel):
    """Separate, file-per-data-type import entry points."""

    def __init__(self, master):
        super().__init__(master)
        self.master_app = master
        self.title("IPSGM · Import Centre")
        # Keep the import centre windowed and resizable instead of forcing fullscreen.
        fit_window(self, width=1120, height=760, min_width=820, min_height=600)
        self.configure(fg_color=("#F4F6FA", "#111827"))
        self.protocol("WM_DELETE_WINDOW", self.close)
        master.withdraw()

        content = ctk.CTkScrollableFrame(self, fg_color="transparent")
        content.pack(fill="both", expand=True)
        top_bar = ctk.CTkFrame(content, fg_color="transparent")
        top_bar.pack(fill="x", padx=24, pady=(12, 4))
        ctk.CTkButton(top_bar, text="← Back to Dashboard", command=self.close,
                      width=175, height=36).pack(side="left")
        ctk.CTkLabel(top_bar, text="Import Centre",
                     font=ctk.CTkFont(size=26, weight="bold")).pack(side="right")
        ctk.CTkLabel(
            content,
            text="Import the complete college workbook in one pass. IPSGM forms, college details, participants and staff are detected automatically; review the records before confirming.",
            wraplength=980, justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 18))

        workbook_card = ctk.CTkFrame(content, corner_radius=14, border_width=1, border_color=("#D8DEE9", "#374151"))
        workbook_card.pack(fill="x", padx=24, pady=(0, 12))
        ctk.CTkLabel(workbook_card, text="College Workbook", font=ctk.CTkFont(size=20, weight="bold")).pack(anchor="w", padx=18, pady=(16, 3))
        ctk.CTkLabel(
            workbook_card,
            text="One Excel workbook containing College Details, Games, Athletics, Cricket and Staff sheets. College code, name and district are read from College Details automatically.",
            wraplength=900, justify="left", text_color=("gray40", "gray70"),
        ).pack(anchor="w", padx=18, pady=(0, 10))
        ctk.CTkButton(workbook_card, text="Choose Workbook & Preview", command=self.open_college_workbook, width=220, height=38).pack(anchor="w", padx=18, pady=(0, 16))

        self._section(
            content,
            "Official IPSGM Entry Forms",
            "Import each official form separately. Participant name, PIN, gender and selected event columns are read from the form.",
        )
        self._form_grid(
            content,
            [
                ("Games · Boys", "games_boys", "Volleyball, Kho Kho, Kabaddi, Cricket, Ball Badminton, Badminton, Table Tennis and Chess."),
                ("Games · Girls", "games_girls", "Volleyball, Kho Kho, Kabaddi, Badminton, Table Tennis and Chess."),
                ("Athletics · Boys", "athletics_boys", "Track, field and relay event selections."),
                ("Athletics · Girls", "athletics_girls", "Track, field and relay event selections."),
                ("Cricket · Boys", "cricket_boys", "Cricket participant roster; each valid row is assigned to Cricket."),
            ],
            category="student",
        )

        room_card = ctk.CTkFrame(content, corner_radius=14, border_width=1, border_color=("#D8DEE9", "#374151"))
        room_card.pack(fill="x", padx=24, pady=(0, 12))
        ctk.CTkLabel(room_card, text="Room Inventory", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", padx=18, pady=(14, 3))
        ctk.CTkLabel(room_card, text="Import room numbers and capacities, then allocate participating colleges.", text_color=("gray40", "gray70")).pack(anchor="w", padx=18, pady=(0, 9))
        ctk.CTkButton(room_card, text="Import Rooms", command=lambda: self.choose_file("room", "room"), width=150, height=36).pack(anchor="w", padx=18, pady=(0, 14))

    def open_college_workbook(self):
        # Import all official forms from one workbook using its College Details sheet.
        self.all_in_one_window = AllInOneWorkbookWindow(self, handlers=self)
    def _section(self, parent, title, subtitle):
        section = ctk.CTkFrame(parent, fg_color="transparent")
        section.pack(fill="x", padx=24, pady=(8, 2))
        ctk.CTkLabel(section, text=title, font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w")
        ctk.CTkLabel(section, text=subtitle, text_color=("gray40", "gray70")).pack(anchor="w", pady=(1, 4))

    def _form_grid(self, parent, options, category):
        grid = ctk.CTkFrame(parent, fg_color="transparent")
        grid.pack(fill="x", padx=24, pady=(2, 8))
        grid.grid_columnconfigure((0, 1, 2), weight=1)
        for index, (label, profile, description) in enumerate(options):
            card = ctk.CTkFrame(grid, corner_radius=12, border_width=1, border_color=("#D8DEE9", "#374151"))
            card.grid(row=index // 3, column=index % 3, sticky="nsew", padx=5, pady=5)
            ctk.CTkLabel(card, text=label, font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", padx=13, pady=(12, 2))
            ctk.CTkLabel(card, text=description, wraplength=260, justify="left",
                         text_color=("gray40", "gray70")).pack(anchor="w", padx=13, pady=(0, 10))
            ctk.CTkButton(card, text="Start import", height=34,
                          command=lambda p=profile, c=category: self.choose_file(c, p)).pack(anchor="w", padx=13, pady=(0, 12))


    def close(self):
        self.destroy()
        if self.master_app.winfo_exists():
            self.master_app.deiconify()
            self.master_app.lift()
            # Deiconifying the root after Import Centre can reset its native
            # zoom state on Windows. Reapply maximization after it is mapped.
            fit_window(self.master_app, maximize=True)
            self.master_app.refresh_colleges()

    def choose_file(self, kind: str, form_profile=None):
        if kind == "room" or form_profile == "room":
            mixed = messagebox.askyesno(
                "Room allocation mode",
                "Choose the room allocation mode.\n\nYES = Mixed (students and staff may share rooms)\nNO = Separate (Excel must include Room Type: STUDENT or STAFF).",
                parent=self,
            )
            self.room_allocation_mode = "MIXED" if mixed else "SEPARATE"
            level = simpledialog.askstring(
                "Competition level", "Allocate rooms for Regional or State?",
                initialvalue="Regional", parent=self,
            )
            if not level or level.strip().casefold() not in {"regional", "state"}:
                messagebox.showwarning("Import cancelled", "Choose Regional or State.", parent=self)
                return
            self.room_competition_level = level.strip().upper()
        # All one-file imports use the same reviewed workbook workflow as
        # All-in-One: sheet selection, dataset classification, mapping,
        # preview, validation and explicit import confirmation.
        expected = {
            "college": "colleges",
            "student": "students",
            "staff": "staff",
            "room": "rooms",
            "other": "colleges",
        }.get(kind)
        if not expected:
            messagebox.showerror("Import type error", "Unsupported import type.", parent=self)
            return
        if form_profile and form_profile.startswith("staff_"):
            expected = "staff"
        elif form_profile and form_profile not in {"college", "room"}:
            expected = "students"
        elif form_profile == "room":
            expected = "rooms"
        self.all_in_one_window = AllInOneWorkbookWindow(
            self, handlers=self, expected_dataset=expected, form_profile=form_profile)

    def _import_colleges(self, records):
        service = CollegeService()
        imported = skipped = 0
        for row_number, row in enumerate(records, start=2):
            code = _value(row, "college code", "code")
            name = _value(row, "college name", "name", "institution")
            if not code or not name:
                raise ValueError(f"Row {row_number}: College Code and College Name are required.")
            existing = service.list_colleges(str(code).strip())
            if any(str(item["college_code"]).casefold() == str(code).strip().casefold() for item in existing):
                skipped += 1
                continue
            service.create_college({
                "college_code": str(code).strip(),
                "name": str(name).strip(),
                "district": _value(row, "district"),
                "student_strength": _value(row, "student strength", "total student strength"),
                "contact_person": _value(
                    row, "contact person", "coordinator", "coordinator name",
                    "principal", "in-charge",
                ),
                "contact_phone": _value(
                    row, "contact phone", "contact number", "coordinator phone",
                    "coordinator mobile", "phone", "mobile",
                ),
            })
            imported += 1
        return {"imported": imported, "skipped": skipped}

    def _college_reference(self, code=None, name=None, connection=None, create_if_missing=False, district=None):
        code = str(code or "").strip()
        name = " ".join(str(name or "").split())
        if connection is None:
            with get_connection() as owned_connection:
                return self._college_reference(
                    code, name, owned_connection, create_if_missing=create_if_missing, district=district)
        if code:
            row = connection.execute(
                "SELECT id, college_code, name FROM colleges WHERE upper(trim(college_code))=upper(?) AND is_active=1",
                (code,),
            ).fetchone()
            if row is not None:
                if name and " ".join(str(row["name"]).split()).casefold() != name.casefold():
                    raise ValueError(
                        f"College Code '{code}' belongs to '{row['name']}', not Excel College Name '{name}'.")
                if district and not connection.execute("SELECT district FROM colleges WHERE id=?", (row["id"],)).fetchone()["district"]:
                    connection.execute("UPDATE colleges SET district=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (str(district).strip(), row["id"]))
                return row
        if name:
            matches = connection.execute(
                "SELECT id, college_code, name FROM colleges WHERE lower(trim(name))=lower(?) AND is_active=1",
                (name,),
            ).fetchall()
            if len(matches) > 1:
                raise ValueError(f"College Name '{name}' matches multiple active colleges. Add College Code.")
            if matches:
                if code and str(matches[0]["college_code"]).casefold() != code.casefold():
                    raise ValueError(
                        f"College Name '{name}' already belongs to college code "
                        f"'{matches[0]['college_code']}', not '{code}'.")
                if district and not connection.execute("SELECT district FROM colleges WHERE id=?", (matches[0]["id"],)).fetchone()["district"]:
                    connection.execute("UPDATE colleges SET district=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (str(district).strip(), matches[0]["id"]))
                return matches[0]
        if create_if_missing and code and name:
            from ipsgm.repositories.college_repository import CollegeRepository
            college_id = CollegeRepository(connection).create({
                "college_code": code.upper(),
                "name": name,
                "district": str(district).strip() if district else None,
                "address": None,
                "contact_person": None,
                "contact_phone": None,
                "contact_email": None,
                "student_strength": None,
            })
            return connection.execute(
                "SELECT id, college_code, name FROM colleges WHERE id=?", (college_id,)
            ).fetchone()
        return None

    def _college_id_by_code(self, code, connection=None):
        row = self._college_reference(code=code, connection=connection)
        return int(row["id"]) if row else None

    def _import_staff(self, records, competition_level="REGIONAL"):
        imported = skipped = 0
        competition_level = str(competition_level or "").strip().upper()
        if competition_level not in {"REGIONAL", "STATE"}:
            raise ValueError("Select Regional or State before importing staff.")
        # If the workbook has no College Code column, this is a single-college
        # staff file: ask once and apply that college to every row.
        has_college_column = any(
            _value(row, "college code", "source college code", "college name", "institution name", "college") is not None
            for row in records
        )
        default_code = None
        if not has_college_column:
            default_code = simpledialog.askstring(
                "Select owning college",
                "This Staff Excel file has no College Code column.\nEnter the owning college code; it will apply to every row:",
                parent=self,
            )
            if not default_code or not default_code.strip():
                raise ValueError("Staff import cancelled: select an owning college code or add a College Code column.")
        with get_connection() as connection:
            service = StaffService(connection)
            for row_number, row in enumerate(records, start=2):
                code = _value(row, "college code", "source college code") or default_code
                college_name = _value(row, "college name", "institution name", "college")
                college = self._college_reference(code, college_name, connection, create_if_missing=True, district=_value(row, 'district'))
                college_id = int(college["id"]) if college else None
                if college_id is None:
                    raise ValueError(
                        f"Row {row_number}: College Name '{college_name or ''}' / College Code '{code or ''}' "
                        "does not match an active college.")
                name = _value(row, "staff name", "full name", "name")
                if not name:
                    raise ValueError(f"Row {row_number}: Staff Name is required.")
                staff_code = _value(row, "cfms id", "staff code", "employee id")
                duplicate = connection.execute(
                    "SELECT id FROM staff_members WHERE college_id=? AND staff_code=? AND is_active=1",
                    (college_id, str(staff_code).strip() if staff_code else None),
                ).fetchone() if staff_code else None
                if duplicate:
                    skipped += 1
                    continue
                category = str(_value(row, "staff category", "category") or "PARTICIPATING_FACULTY").strip().upper().replace(" ", "_")
                if category in {"PARTICIPATING_FACULTY", "OFFICIATING"}:
                    normalized_category = category
                elif category in {"FACULTY", "PARTICIPATING"}:
                    normalized_category = "PARTICIPATING_FACULTY"
                else:
                    normalized_category = "OFFICIATING"
                raw_gender = str(_value(row, "gender") or "").strip().casefold()
                normalized_gender = {
                    "m": "Male", "male": "Male", "men": "Male", "boy": "Male",
                    "f": "Female", "female": "Female", "women": "Female", "girl": "Female",
                    "other": "Other",
                }.get(raw_gender)
                if raw_gender and normalized_gender is None:
                    raise ValueError(f"Row {row_number}: Gender must be Male, Female or Other.")
                staff_id = service.create_staff(
                    college_id=college_id,
                    full_name=str(name),
                    staff_code=str(staff_code).strip() if staff_code else None,
                    gender=normalized_gender,
                    designation=str(_value(row, "designation") or "") or None,
                    mobile=str(_value(row, "mobile", "phone") or "") or None,
                    date_of_birth=str(_value(row, "date of birth", "dob", "birth date") or "") or None,
                    staff_category=normalized_category,
                )
                # Staff participate in Games only. Split every comma/semicolon/newline
                # entry and resolve the exact competition (Singles and Doubles are
                # separate official events, not generic Badminton/Table Tennis).
                games_value = _value(row, "games", "game", "staff games", "events")
                if games_value and normalized_category == "PARTICIPATING_FACULTY":
                    tokens = service.split_staff_game_labels(games_value)
                    levels = {
                        str(level["code"]).upper(): int(level["id"])
                        for level in connection.execute(
                            "SELECT id, code FROM competition_levels"
                        ).fetchall()
                    }
                    seen_event_ids = set()
                    for token in tokens:
                        events = service.find_staff_events(token, normalized_gender)
                        if not events:
                            raise ValueError(
                                f"Row {row_number}: staff game '{token}' does not match an official staff game "
                                f"for {normalized_gender or 'the selected gender'}."
                            )
                        for event in events:
                            event_id = int(event["id"])
                            if event_id in seen_event_ids:
                                continue
                            seen_event_ids.add(event_id)
                            if competition_level not in levels:
                                raise ValueError(
                                    f"Row {row_number}: {competition_level.title()} competition level is not configured."
                                )
                            service.assign_event(
                                staff_id=staff_id,
                                staff_event_id=event_id,
                                competition_level=competition_level,
                            )
                imported += 1
        return {"imported": imported, "skipped": skipped}

    def _import_rooms(self, records):
        imported = skipped = 0
        mode = getattr(self, "room_allocation_mode", "MIXED")
        level = getattr(self, "room_competition_level", "REGIONAL")
        host_ids = set()
        with get_connection() as connection:
            service = RoomAllocationService(connection)
            host_id = ensure_default_host_college(connection)
            for row_number, row in enumerate(records, start=2):
                number = _value(row, "room number", "room")
                capacity = _value(row, "room limit", "capacity", "room capacity")
                if not number or capacity is None:
                    raise ValueError(f"Row {row_number}: Room Number and Room Limit are required.")
                room_type = "MIXED"
                if mode == "SEPARATE":
                    raw_type = str(_value(row, "room type", "allocation type", "room category") or "").strip().upper()
                    if raw_type not in {"STUDENT", "STAFF"}:
                        raise ValueError(
                            f"Row {row_number}: Separate mode requires Room Type with STUDENT or STAFF.")
                    room_type = raw_type
                duplicate = connection.execute(
                    "SELECT id FROM accommodation_rooms WHERE host_college_id=? AND lower(room_number)=lower(?) AND is_active=1",
                    (host_id, str(number).strip()),
                ).fetchone()
                if duplicate:
                    skipped += 1
                    host_ids.add(host_id)
                    continue
                service.create_room(
                    host_college_id=host_id,
                    room_number=str(number),
                    student_capacity=int(capacity),
                    room_type=room_type,
                )
                host_ids.add(host_id)
                imported += 1

            # Automatically allocate every active participating college into the
            # rooms just imported. Existing allocations are counted to prevent duplicates.
            colleges = connection.execute(
                """SELECT c.id,
                          (SELECT COUNT(*) FROM students s WHERE s.college_id=c.id AND s.is_active=1) AS students,
                          (SELECT COUNT(*) FROM staff_members f WHERE f.college_id=c.id AND f.is_active=1) AS staff
                   FROM colleges c WHERE c.is_active=1
                   ORDER BY c.college_code"""
            ).fetchall()
            allocation_summary = []
            for college in colleges:
                if int(college["id"]) == host_id:
                    continue
                if int(college["students"]) + int(college["staff"]) == 0:
                    continue
                outcome = None
                for host_id in sorted(host_ids):
                    outcome = service.allocate_college(
                        host_college_id=host_id,
                        participant_college_id=int(college["id"]),
                        competition_level=level,
                        allocation_mode=mode,
                    )
                    if outcome["remaining_students"] == 0:
                        break
                if outcome:
                    allocation_summary.append(
                        f'{college["id"]}: {outcome["total_allocated_students"]} allocated, '
                        f'{outcome["remaining_students"]} unallocated')
        return {
            "imported": imported, "skipped": skipped,
            "allocation_mode": mode, "competition_level": level,
            "allocation_summary": allocation_summary,
        }

    def _import_points(self, records):
        imported = skipped = 0
        with get_connection() as connection:
            service = EventPointsService(connection)
            for row_number, row in enumerate(records, start=2):
                college_code = _value(row, "college code")
                college_name = _value(row, "college name", "institution name", "college")
                college = self._college_reference(college_code, college_name, connection)
                if college is None:
                    raise ValueError(
                        f"Row {row_number}: College Name '{college_name or ''}' / Code '{college_code or ''}' "
                        "does not match an active college.")
                college_code = college["college_code"]
                pin = _value(row, "participant pin", "pin", "pin number")
                event_name = _value(row, "event", "event name")
                score = _value(row, "score", "points", "numerical score")
                if not all(value is not None for value in (college_code, pin, event_name, score)):
                    raise ValueError(f"Row {row_number}: Event, College Code, Participant PIN and Score are required.")
                assignment = connection.execute(
                    """SELECT a.id FROM event_assignments a
                       JOIN students s ON s.id=a.student_id
                       JOIN colleges c ON c.id=s.college_id
                       JOIN events e ON e.id=a.event_id
                       WHERE upper(c.college_code)=upper(?) AND upper(s.pin_number)=upper(?)
                         AND lower(e.event_name)=lower(?) AND a.is_active=1 AND s.is_active=1""",
                    (str(college_code).strip(), str(pin).strip(), str(event_name).strip()),
                ).fetchone()
                if assignment is None:
                    raise ValueError(f"Row {row_number}: No active event assignment matches college {college_code}, PIN {pin}, event '{event_name}'. Import students and assign events first.")
                service.record_score(assignment_id=int(assignment["id"]), points=score)
                imported += 1
        return {"imported": imported, "skipped": skipped}
