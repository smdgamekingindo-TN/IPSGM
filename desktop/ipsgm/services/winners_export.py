"""Event-wise first and second places across all colleges."""
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill


def export_winners(connection, level, path, *, category=None):
    level = level.strip().upper()
    if level not in {"REGIONAL", "STATE"}:
        raise ValueError("Choose Regional or State.")
    events = {"Games": {}, "Sports": {}, "Staff Games": {}}
    if category is not None and category not in events:
        raise ValueError("Unknown event category.")
    for row in connection.execute("""
        SELECT id, event_name, sport_type FROM events
        WHERE is_active=1 AND gender_category!='Female' ORDER BY id
    """):
        sheet = "Sports" if row["sport_type"] == "athletics" else "Games"
        events[sheet][row["id"]] = row["event_name"]
    for row in connection.execute("""
        SELECT id, event_name, gender_category FROM staff_events WHERE is_active=1 ORDER BY id
    """):
        events["Staff Games"][row["id"]] = f'{row["event_name"]} · {row["gender_category"]}'

    results = defaultdict(dict)
    rows = connection.execute("""
        SELECT CASE WHEN e.sport_type='athletics' THEN 'Sports' ELSE 'Games' END AS sheet,
               e.id AS event_id, r.place, c.id AS college_id, c.name AS college,
               s.participant_name AS person, s.id AS person_id, c.college_code, s.pin_number,
               (limits.max_on_field > CASE WHEN e.sport_type='athletics' THEN 2 ELSE 1 END) AS team
        FROM event_result_entries r
        JOIN event_assignments a ON a.id=r.assignment_id
        JOIN students s ON s.id=a.student_id
        JOIN events e ON e.id=a.event_id
        LEFT JOIN event_participation_limits limits ON limits.event_id=e.id
        JOIN colleges c ON c.id=s.college_id
        JOIN competition_levels l ON l.id=a.competition_level_id
        WHERE l.code=? AND a.is_active=1 AND s.is_active=1 AND c.is_active=1
          AND s.approval_status='APPROVED' AND r.placement_confirmed=1 AND r.place IN (1,2) AND r.tied=0
        UNION ALL
        SELECT 'Staff Games', a.staff_event_id, r.place, c.id, c.name,
               s.full_name, s.id, c.college_code, s.staff_code, limits.event_format='TEAM'
        FROM staff_event_result_entries r
        JOIN staff_event_assignments a ON a.id=r.assignment_id
        JOIN staff_members s ON s.id=a.staff_id
        LEFT JOIN staff_event_participation_limits limits ON limits.staff_event_id=a.staff_event_id
        JOIN colleges c ON c.id=s.college_id
        JOIN competition_levels l ON l.id=a.competition_level_id
        WHERE l.code=? AND s.is_active=1 AND c.is_active=1
          AND s.approval_status='APPROVED' AND r.place IN (1,2) AND r.tied=0
        ORDER BY college, person, person_id
    """, (level, level))
    for row in rows:
        if category and row["sheet"] != category:
            continue
        if row["sheet"] == "Sports":
            # Relay results retain each athlete's identity.
            results["Sports", row["event_id"], row["place"]][row["person_id"]] = (
                row["college"], row["college_code"], row["pin_number"], row["person"])
            continue
        # Each team member has a result, but the college appears only once.
        field = "college" if row["team"] else "person"
        results[row["sheet"], row["event_id"], row["place"]][row[field + "_id"]] = row[field]

    book = Workbook()
    book.remove(book.active)
    for title, catalogue in events.items():
        if category and title != category:
            continue
        sheet = book.create_sheet(title)
        sports = title == "Sports"
        sheet.merge_cells("A1:F1" if sports else "A1:C1")
        sheet["A1"] = f"IPSGM  ·  {level.title()}  /  {title}  —  Winners and runners-up"
        headers = (["Event", "Place", "College Name", "College Code", "PIN", "Name"]
                   if sports else ["Event", "1st", "2nd"])
        sheet.append(headers)
        widths = (24, 12, 40, 18, 22, 32) if sports else (34, 40, 40)
        for col, width in zip("ABCDEF", widths):
            sheet.column_dimensions[col].width = width
        records = []
        for event_id, event in catalogue.items():
            if sports:
                for place, label in ((1, "1st"), (2, "2nd")):
                    people = results[title, event_id, place].values()
                    for person in people or [("—",) * 4]:
                        records.append([event, label, *person])
            else:
                records.append([event] + [
                    "\n".join(results[title, event_id, place].values()) or "—"
                    for place in (1, 2)])
        for index, cells in enumerate(records, 3):
            for column, value in enumerate(cells, 1):
                cell = sheet.cell(index, column, value)
                cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                cell.font = Font(name="Calibri", size=11, bold=column == 1, color="19334D")
                cell.fill = PatternFill("solid", fgColor="EFF5FB" if index % 2 else "FFFFFF")
            lines = max(sum(1 + len(line) // 34 for line in value.splitlines()) for value in cells)
            sheet.row_dimensions[index].height = min(405, max(36, 16 * lines + 8))
        for i, color in ((1, "17365D"), (2, "126C79")):
            sheet.row_dimensions[i].height = 28
            for cell in sheet[i]:
                cell.font = Font(bold=True, color="FFFFFF", size=13 if i == 1 else 11)
                cell.fill = PatternFill("solid", fgColor=color)
                cell.alignment = Alignment(vertical="center", indent=1)
        sheet.freeze_panes = "B3"
        sheet.print_title_rows = "1:2"
        sheet.page_setup.orientation = "landscape"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
    book.save(path)
