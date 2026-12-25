"""Read meet entry forms and the editable lists exported by each workspace."""
from collections import defaultdict
from pathlib import Path
import re

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from ipsgm.services.participant_data_validator import GENDER_ALIASES
from ipsgm.services.participant_import_service import ParticipantImportService
from ipsgm.services.room_allocation_service import RoomAllocationService, ensure_default_host_college
from ipsgm.services.staff_service import StaffService


HEADERS = {
    "Students": ("College Code", "College Name", "PIN", "Participant Name", "Gender", "Sports", "Games", "Approval"),
    "Staff": ("College Code", "College Name", "Staff Name", "Staff Code", "Gender", "Games", "State Games", "Approval"),
    "Rooms": ("Room Number", "Room Limit", "Room Type"),
}
MARKS = {"✓", "✔", "√", "☑", "x", "yes", "1", "true", "y"}


def clean(value):
    return "" if value is None else " ".join(str(value).split())


def key(value):
    return re.sub("[^a-z0-9]", "", clean(value).lower())


def form_events(sheet, rows, header):
    """Read group headings once. A merged tick belongs to one event only."""
    columns = {}
    groups = {}
    for region in sheet.merged_cells.ranges:
        if region.min_row == header + 1 and region.max_col > region.min_col:
            for col in range(region.min_col - 1, region.max_col):
                groups[col] = clean(rows[header][region.min_col - 1])
    group_last_sub = {}
    for region in sheet.merged_cells.ranges:
        if region.min_row == header + 1 and region.max_col > region.min_col:
            subs = [
                clean(rows[r][c - 1])
                for c in range(region.min_col, region.max_col + 1)
                for r in range(header + 1, min(len(rows), header + 7))
                if key(rows[r][c - 1]) in {"singles", "doubles"}
            ]
            if subs:
                for c in range(region.min_col - 1, region.max_col):
                    group_last_sub[c] = subs[-1]
    previous = ""
    for col, cell in enumerate(rows[header]):
        if col < 2:
            continue
        heading = groups.get(col, clean(cell))
        if key(heading) in {"pin", "pinnumber", "staffcode", "cfmsid", "gender", "designation"}:
            continue
        sub = next((clean(row[col]) for row in rows[header+1:header+7]
                    if key(row[col]) in {"singles", "doubles"}), "")
        if sub:
            base_heading = heading or previous
            if base_heading:
                previous = re.sub(r" (Singles|Doubles)$", "", base_heading, flags=re.I) + " " + sub
                columns[col] = previous.rstrip(".")
        elif heading:
            previous = heading
            suffix = group_last_sub.get(col, "")
            columns[col] = (previous + " " + suffix if suffix else previous).rstrip(".")
        # A completely blank spacer column must not inherit the previous
        # event. Doing so made a tick in a spacer appear as the prior sport
        # (for example Badminton Doubles) during Qt Excel imports.
    return columns


def checked_events(sheet, rows, header):
    columns = form_events(sheet, rows, header)
    spans = {(r.min_row, r.min_col - 1): r.max_col for r in sheet.merged_cells.ranges
             if r.min_row > header + 1 and r.min_col != r.max_col}
    for number, values in enumerate(rows[header+1:], header+2):
        labels = []
        for col, label in columns.items():
            if clean(values[col]).lower() not in MARKS:
                continue
            # A tick under a blank spacer may extend across the actual subheading.
            # Stay inside the anchor sport even when a merge overlaps the next sport.
            end = spans.get((number, col), col + 1)
            if not rows[header][col] and end > col + 1:
                sport = re.sub(r" (Singles|Doubles)$", "", label, flags=re.I)
                for pos in range(col + 1, end):
                    candidate = columns.get(pos, "")
                    if candidate.lower() in {(sport + " Singles").lower(), (sport + " Doubles").lower()}:
                        label = candidate
                        break
            if key(label) == "tripplejump":
                label = "Triple Jump"
            if label not in labels:
                labels.append(label)
        yield number, labels


def read_sheet(sheet, kind):
    rows = list(sheet.values)
    for index, row in enumerate(rows[:30]):
        fields = {key(value): col for col, value in enumerate(row) if clean(value)}
        if kind == "Rooms" and "roomnumber" in fields and {"roomlimit", "capacity"} & fields.keys():
            break
        if kind == "Students" and {"pin", "pinnumber"} & fields.keys() and {"nameoftheparticipant", "participantname", "studentname"} & fields.keys():
            break
        if kind == "Staff" and {"staffname", "fullname", "facultyname", "nameoftheparticipant",
                                "nameofthestaff", "nameofthefaculty", "nameofthestaffmember"} & fields.keys():
            break
    else:
        return []

    meta = [clean(v) for r in rows[:index] for v in r if clean(v)]
    title = " ".join(meta).lower()
    gender = "Female" if re.search(r"\b(girls|women)\b", title) else (
        "Male" if re.search(r"\b(boys|men)\b", title) else "")
    code = name = ""
    for line in meta:
        if "polytechnic" in line.lower() and "code" in line.lower():
            match = re.search(r"code\s*[:\-]?\s*(.*?)\s*([0-9]+)$", line, re.I)
            if match:
                name, code = match[1].strip(" ,-"), match[2]
    detailed = bool(code) and "collegecode" not in fields
    if detailed and not gender and "gender" not in fields:
        raise ValueError(f"{sheet.title} needs Boys, Girls, Men or Women in the heading, or a Gender column.")
    events = dict(checked_events(sheet, rows, index)) if detailed else {}
    result = []
    for number, values in enumerate(rows[index+1:], index+2):
        def get(*labels):
            return next((clean(values[fields[label]]) for label in labels if label in fields), "")

        where = f"{sheet.title}, row {number}"
        if kind == "Rooms":
            room, limit = get("roomnumber"), get("roomlimit", "capacity")
            if not room and not limit:
                continue
            if not room or not limit.isdecimal() or int(limit) < 1:
                raise ValueError(f"{where} needs a room number and a positive whole room limit.")
            result.append(dict(room=room, capacity=int(limit), room_type=get("roomtype").upper() or "MIXED", where=where))
            continue

        if detailed and key(values[0]).startswith(("date", "note", "signature")):
            break
        person = (get("participantname", "nameoftheparticipant", "studentname") if kind == "Students"
                  else get("staffname", "fullname", "facultyname", "nameoftheparticipant",
                           "nameofthestaff", "nameofthefaculty", "nameofthestaffmember"))
        pin = get("pin", "pinnumber") if kind == "Students" else get("staffcode", "cfmsid", "pin")
        # Ignore clearly labelled test/sample/demo rows from college workbooks.
        # Match whole words so legitimate names such as "Contest" are unaffected.
        if re.search(r"\b(?:test|sample|demo)\b", f"{person} {pin}", re.IGNORECASE):
            continue
        if not person and not pin:
            continue
        college = get("collegecode") or code
        if "collegecode" in fields:
            code_cell = sheet.cell(number, fields["collegecode"] + 1)
            if isinstance(code_cell.value, int) and re.fullmatch("0+", code_cell.number_format):
                college = college.zfill(len(code_cell.number_format))
        if not college or not person or (kind == "Students" and not pin):
            raise ValueError(f"{where} is missing a college code, name or student PIN.")
        sex = get("gender") or gender
        if sex and sex.lower() not in GENDER_ALIASES:
            raise ValueError(f"{where} has an unknown gender value.")
        item = dict(college_code=college.upper(), college_name=get("collegename") or name,
                    gender=GENDER_ALIASES.get(sex.lower()), where=where)
        if kind == "Staff":
            games = ", ".join(events[number]) if detailed else get("games")
            item.update(full_name=person, staff_code=pin, games=games, state=get("stategames"))
        else:
            item.update(participant_name=person, pin_number=re.sub(r"\s+", "", pin).upper(),
                        games=get("games"), sports=get("sports"))
            if detailed:
                if re.search(r"\bath+e?let", title):
                    item["sports"] = events[number]
                    item["games"] = []
                else:
                    item["games"] = events[number]
                    item["sports"] = []
        result.append(item)
    return result


def read_workbook(path, kind):
    book = load_workbook(path, data_only=True)
    try:
        records = [(sheet.title, rows) for sheet in book if (rows := read_sheet(sheet, kind))]
    finally:
        book.close()
    if not records:
        raise ValueError(f"No {kind.lower()} found. Expected columns include " + ", ".join(HEADERS[kind][:4]) + ".")
    return records


def college_id(db, row):
    code, name = row["college_code"], row["college_name"]
    found = db.execute("SELECT id, name, is_active FROM colleges WHERE college_code=? COLLATE NOCASE", (code,)).fetchone()
    placeholder = f"College {code}"
    if not found:
        return db.execute("INSERT INTO colleges (college_code,name) VALUES (?,?)", (code, name or placeholder)).lastrowid
    if not found["is_active"]:
        raise ValueError(f"College {code} is inactive.")
    if name and found["name"] == placeholder:
        db.execute("UPDATE colleges SET name=? WHERE id=?", (name, found["id"]))
    return found["id"]


def add_staff(db, service, cid, row):
    code, name = row["staff_code"], row["full_name"]
    if db.execute("""SELECT 1 FROM staff_members WHERE college_id=? AND is_active=1 AND
                     ((?<>'' AND staff_code=? COLLATE NOCASE) OR
                      (?='' AND COALESCE(staff_code,'')='' AND full_name=? COLLATE NOCASE))""",
                  (cid, code, code, code, name)).fetchone():
        return False
    sid = service.create_staff(college_id=cid, full_name=name, staff_code=code or None, gender=row["gender"])
    for level, games in (("REGIONAL", row["games"]), ("STATE", row["state"])):
        seen = set()
        for token in service.split_staff_game_labels(games):
            matches = service.find_staff_events(token, row["gender"])
            if not matches:
                raise ValueError(f"{row['where']} has an unknown staff game '{token}'.")
            for event in matches:
                if event["id"] not in seen:
                    service.assign_event(staff_id=sid, staff_event_id=event["id"], competition_level=level)
                    seen.add(event["id"])
    return True


def import_workbooks(db, kind, files):
    """The caller's connection commits all selected files together."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    added = skipped = conflicts = unmatched = 0
    pending_event_details = []
    if kind == "Rooms":
        host = ensure_default_host_college(db)
        rooms = RoomAllocationService(db)
    elif kind == "Staff":
        staff = StaffService(db)
    else:
        students = ParticipantImportService(db)
    for path, sheets in files:
        for sheet, rows in sheets:
            groups = defaultdict(list)
            for row in rows:
                if kind == "Rooms":
                    if db.execute("""SELECT 1 FROM accommodation_rooms
                                     WHERE host_college_id=? AND room_number=? COLLATE NOCASE""",
                                  (host, row["room"])).fetchone():
                        skipped += 1
                        continue
                    rooms.create_room(host_college_id=host, room_number=row["room"],
                                      student_capacity=row["capacity"], room_type=row["room_type"])
                    added += 1
                elif kind == "Staff":
                    if add_staff(db, staff, college_id(db, row), row):
                        added += 1
                    else:
                        skipped += 1
                else:
                    if kind == "Students":
                        # The detailed entry form mixes Games and Athletics
                        # columns. Classify each selected event from the
                        # official catalogue rather than trusting the heading.
                        selected = ParticipantImportService._event_labels(
                            [*ParticipantImportService._event_labels(row.get("sports")),
                             *ParticipantImportService._event_labels(row.get("games"))]
                        )
                        sports, games = [], []
                        for label in selected:
                            matched = students._match_event(label, row.get("gender"))
                            event_type = ""
                            if matched:
                                event_row = db.execute(
                                    "SELECT sport_type FROM events WHERE id=?",
                                    (matched["id"],),
                                ).fetchone()
                                event_type = str(event_row["sport_type"] or "").casefold() if event_row else ""
                            (sports if event_type == "athletics" else games).append(label)
                        row["sports"], row["games"] = sports, games
                    groups[college_id(db, row)].append(row)
            for cid, group in groups.items():
                report = students.import_records(college_id=cid, source_file=Path(path).name,
                                                 source_sheet=sheet, records=group)
                added += report["inserted"]
                skipped += len(report["duplicates"])
                conflicts += sum(d["reason"] == "identity_conflict" for d in report["duplicates"])
                unmatched += report["event_preferences"]["unmatched"]
                pending_event_details.extend(
                    detail for detail in report.get("event_preference_details", [])
                    if detail.get("status") == "PENDING"
                )
    return added, skipped, conflicts, unmatched, pending_event_details


def write_workbook(path, kind, rows):
    book = Workbook()
    sheet = book.active
    sheet.title = kind
    sheet.append(HEADERS[kind])
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="194C8C")
        cell.font = Font(color="FFFFFF", bold=True)
        sheet.column_dimensions[cell.column_letter].width = 38 if cell.value in {
            "College Name", "Participant Name", "Staff Name", "Sports", "Games", "State Games"
        } else 19
    for number, row in enumerate(rows, 2):
        sheet.append(row)
        for col in range(1, len(row) + 1):
            cell = sheet.cell(number, col)
            if isinstance(cell.value, str):
                cell.data_type = "s"
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    book.save(path)
    book.close()
