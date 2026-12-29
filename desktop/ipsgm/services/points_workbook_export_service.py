"""Export scored event entries in the same detailed workbook layout used for college imports."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill


class PointsWorkbookExportService:
    """Writes the detailed college entry-form layout with points in event cells."""

    MAX_IMPORT_SHEETS = 20

    def __init__(self, connection):
        self.connection = connection

    def export(
        self,
        path: str | Path,
        *,
        competition_level: str,
        college_id: int | None = None,
        student_event_id: int | None = None,
        staff_event_id: int | None = None,
    ) -> dict[str, int]:
        level = str(competition_level or "").strip().upper()
        if level not in {"REGIONAL", "STATE"}:
            raise ValueError("Competition level must be Regional or State.")

        groups: dict[tuple[int, str], dict[str, Any]] = {}

        student_filters = ["a.is_active=1", "s.is_active=1", "e.is_active=1", "s.approval_status='APPROVED'", "cl.code=?"]
        student_params: list[Any] = [level]
        if college_id is not None:
            student_filters.append("s.college_id=?")
            student_params.append(int(college_id))
        if staff_event_id is not None:
            student_filters.append("1=0")
        elif student_event_id is not None:
            student_filters.append("e.id=?")
            student_params.append(int(student_event_id))
        student_rows = self.connection.execute(
            """SELECT s.id AS participant_id, s.pin_number AS participant_code,
                      s.participant_name, s.gender, c.id AS college_id,
                      c.college_code, c.name AS college_name, e.id AS event_id,
                      e.event_name, e.sport_type, rr.points
               FROM event_assignments a
               JOIN students s ON s.id=a.student_id
               JOIN colleges c ON c.id=s.college_id
               JOIN events e ON e.id=a.event_id
               JOIN competition_levels cl ON cl.id=a.competition_level_id
               LEFT JOIN event_result_entries rr ON rr.assignment_id=a.id
               WHERE """ + " AND ".join(student_filters) +
            " ORDER BY c.college_code, s.gender, s.participant_name COLLATE NOCASE, e.event_name",
            student_params,
        ).fetchall()

        staff_filters = ["s.is_active=1", "e.is_active=1", "s.approval_status='APPROVED'", "cl.code=?"]
        staff_params: list[Any] = [level]
        if college_id is not None:
            staff_filters.append("s.college_id=?")
            staff_params.append(int(college_id))
        if student_event_id is not None:
            staff_filters.append("1=0")
        elif staff_event_id is not None:
            staff_filters.append("e.id=?")
            staff_params.append(int(staff_event_id))
        staff_rows = self.connection.execute(
            """SELECT s.id AS participant_id, COALESCE(s.staff_code, '') AS participant_code,
                      s.full_name AS participant_name, s.gender, c.id AS college_id,
                      c.college_code, c.name AS college_name, e.id AS event_id,
                      e.event_name, 'games' AS sport_type, rr.points
               FROM staff_event_assignments a
               JOIN staff_members s ON s.id=a.staff_id
               JOIN colleges c ON c.id=s.college_id
               JOIN staff_events e ON e.id=a.staff_event_id
               JOIN competition_levels cl ON cl.id=a.competition_level_id
               LEFT JOIN staff_event_result_entries rr ON rr.assignment_id=a.id
               WHERE """ + " AND ".join(staff_filters) +
            " ORDER BY c.college_code, s.gender, s.full_name COLLATE NOCASE, e.event_name",
            staff_params,
        ).fetchall()

        def add_rows(rows, kind: str) -> None:
            for raw in rows:
                row = dict(raw)
                key = (int(row["college_id"]), kind)
                group = groups.setdefault(key, {
                    "college_code": str(row["college_code"]),
                    "college_name": str(row["college_name"]),
                    "events": {},
                    "participants": {},
                })
                group["events"].setdefault(
                    str(row["event_name"]), (str(row["sport_type"]), int(row["event_id"]))
                )
                participant = group["participants"].setdefault(int(row["participant_id"]), {
                    "name": str(row["participant_name"] or ""),
                    "code": str(row["participant_code"] or ""),
                    "gender": str(row["gender"] or ""),
                    "points": {},
                })
                # Event names are unique within a participant's gender/category.
                # Keeping one visible column per event mirrors the college form.
                participant["points"][str(row["event_name"])] = row["points"]

        add_rows(student_rows, "Students")
        add_rows(staff_rows, "Staff")
        if not groups:
            raise ValueError("No approved event assignments were found for these filters.")
        if len(groups) > self.MAX_IMPORT_SHEETS:
            raise ValueError(
                f"This export needs {len(groups)} worksheets, but IPSGM imports at most "
                f"{self.MAX_IMPORT_SHEETS} at once. Select one college and export again."
            )

        workbook = Workbook()
        workbook.remove(workbook.active)
        participant_count = 0
        for (owner_id, kind), group in sorted(
            groups.items(), key=lambda item: (item[1]["college_code"], item[0][1])
        ):
            suffix = "Students" if kind == "Students" else "Staff"
            raw_title = f'{group["college_code"]}-{suffix}'
            sheet_title = re.sub(r"[\\/*?:\[\]]", "-", raw_title)[:31]
            sheet = workbook.create_sheet(sheet_title)
            sheet.sheet_view.showGridLines = False
            title = (
                "GAMES & ATHLETICS DETAILED ENTRY FORM"
                if kind == "Students" else "STAFF GAMES DETAILED ENTRY FORM"
            )
            sheet["A4"] = f"{title} · {level.title()}"
            sheet["A4"].font = Font(bold=True, size=14)
            sheet["A5"] = (
                f'NAME OF THE POLYTECHNIC & CODE: '
                f'{group["college_name"]}, {group["college_code"]}'
            )
            sheet["A5"].font = Font(bold=True)

            event_names = sorted(
                group["events"],
                key=lambda name: (
                    group["events"][name][0].casefold(),
                    name.casefold(),
                ),
            )
            person_heading = "NAME OF THE PARTICIPANT" if kind == "Students" else "NAME OF THE STAFF"
            code_heading = "PIN" if kind == "Students" else "STAFF CODE"
            identity = ["Sl.No", person_heading, code_heading]
            if kind == "Staff":
                identity.append("Gender")
            headers = identity + event_names
            for column, header in enumerate(headers, 1):
                cell = sheet.cell(7, column, header)
                cell.fill = PatternFill("solid", fgColor="194C8C")
                cell.font = Font(color="FFFFFF", bold=True)
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            sheet.row_dimensions[7].height = 34

            participants = sorted(
                group["participants"].values(),
                key=lambda item: (item["gender"].casefold(), item["name"].casefold()),
            )
            for number, participant in enumerate(participants, 1):
                excel_row = 12 + number
                values = [
                    number, participant["name"], participant["code"],
                    *([participant["gender"]] if kind == "Staff" else []),
                    *(participant["points"].get(event_name) for event_name in event_names),
                ]
                for column, value in enumerate(values, 1):
                    cell = sheet.cell(excel_row, column, value)
                    if column > len(identity) and value is not None:
                        cell.number_format = "0"
                        cell.alignment = Alignment(horizontal="center")
                participant_count += 1

            sheet.column_dimensions["A"].width = 9
            sheet.column_dimensions["B"].width = 32
            sheet.column_dimensions["C"].width = 20
            sheet.column_dimensions["D"].width = 14
            for column in range(len(identity) + 1, len(headers) + 1):
                sheet.column_dimensions[sheet.cell(7, column).column_letter].width = 18
            if event_names:
                last_column = sheet.cell(7, len(headers)).column_letter
                last_row = 12 + len(participants)
                sheet.auto_filter.ref = f"A7:{last_column}{last_row}"
            sheet.freeze_panes = "E13" if kind == "Staff" else "D13"
            sheet.sheet_properties.pageSetUpPr.fitToPage = True
            sheet.page_setup.orientation = "landscape"
            sheet.page_setup.fitToWidth = 1
            sheet.page_setup.fitToHeight = 0

        workbook.save(path)
        workbook.close()
        return {"sheets": len(groups), "participants": participant_count}
