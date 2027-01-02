"""Boys' championship standings and the three college points forms."""
from collections import Counter
from copy import copy
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import PatternFill

TEMPLATES = Path(__file__).resolve().parents[2] / "assets" / "points"
FORMS = {
    "Final": "ALL COLLEGES FINAL POINTS.xlsx",
    "Sports": "POINTS FORMAT FOR SPORTS.xlsx",
    "Games": "POINTS FORMAT FOR GAMES.xlsx",
}
SPORTS = tuple("ath-b-" + key for key in (
    "100m", "200m", "400m", "800m", "1500m", "long-jump", "high-jump",
    "triple-jump", "shot-put", "discus", "javelin", "100x4", "400x4",
))
GAMES = tuple("game-b-" + key for key in (
    "volleyball", "kho-kho", "kabaddi", "ball-badminton", "badminton-singles",
    "badminton-doubles", "table-tennis-singles", "table-tennis-doubles", "chess",
))
RELAYS = {"ath-b-100x4", "ath-b-400x4"}


class Championship:
    def __init__(self, connection, level):
        self.colleges = {}
        self.players = {}
        self.scores = {}
        self.details = {}
        self.positions = {}
        self.fourths = Counter()
        self.events = {"Sports": list(SPORTS), "Games": list(GAMES)}
        self.extra = {}
        # Include active events beyond the original templates even before scoring.
        for event in connection.execute("""
            SELECT event_code, event_name, sport_type FROM events
            WHERE is_active=1 AND gender_category='Male' ORDER BY id
        """):
            category = "Games" if event["sport_type"] == "games" else "Sports"
            code = event["event_code"]
            if code not in self.events[category]:
                self.events[category].append(code)
                self.extra[code] = event["event_name"]
        rows = connection.execute("""
            WITH results AS (
                SELECT s.college_id, s.id AS student_id, s.participant_name, s.pin_number,
                       e.event_code, e.event_name, e.sport_type, r.points,
                       r.placement_confirmed, r.place, r.tied
                FROM event_result_entries r
                JOIN event_assignments a ON a.id=r.assignment_id
                JOIN students s ON s.id=a.student_id
                JOIN events e ON e.id=a.event_id
                JOIN competition_levels l ON l.id=a.competition_level_id
                WHERE l.code=? AND a.is_active=1 AND s.is_active=1
                  AND s.approval_status='APPROVED' AND e.is_active=1
                  AND e.gender_category='Male'
            )
            SELECT c.id, c.college_code, c.name, results.*
            FROM colleges c LEFT JOIN results ON results.college_id=c.id
            WHERE c.is_active=1
            ORDER BY c.college_code, participant_name COLLATE NOCASE, student_id, event_code
        """, (level.upper(),))
        for row in rows:
            cid, sid = row["id"], row["student_id"]
            self.colleges[cid] = (row["college_code"], row["name"])
            scores = self.scores.setdefault(cid, {})
            if sid is None:
                continue
            code, points = row["event_code"], row["points"]
            games = row["sport_type"] == "games"
            self.players[sid] = (cid, row["participant_name"], row["pin_number"])
            self.details.setdefault(sid, {})[code] = points
            if row["placement_confirmed"]:
                self.positions[sid, code] = "Tie" if row["tied"] else (
                    "1st", "2nd", "3rd", "4th"
                )[row["place"] - 1]
            # One entry per college in a game or relay, even with multiple players.
            if games or code in RELAYS:
                scores[code] = max(scores.get(code, 0), points)
            else:
                scores[code] = scores.get(code, 0) + points
                if row["placement_confirmed"] and row["place"] == 4:
                    self.fourths[sid] += 1

    def leaders(self):
        sports, games, overall, individual = {}, {}, {}, {}
        for cid, scores in self.scores.items():
            label = " · ".join(self.colleges[cid])
            sports[label] = sum(scores.get(k, 0) for k in self.events["Sports"])
            games[label] = sum(scores.get(k, 0) for k in self.events["Games"])
            if sports[label] and games[label]:
                overall[label] = sports[label] + games[label]
        for sid, (cid, name, pin) in self.players.items():
            total = sum(self.details[sid].get(k, 0) for k in self.events["Sports"]
                        if k not in RELAYS)
            individual[sid] = (total, self.fourths[sid])
        best = max(individual.values(), default=(0, 0))
        athletes = {}
        for sid, value in individual.items():
            if value == best:
                cid, name, pin = self.players[sid]
                athletes[f"{name} ({pin}) · {self.colleges[cid][1]}"] = value[0]

        def winners(scores):
            points = max(scores.values(), default=0)
            if not points:
                return "No eligible leader yet"
            names = [name for name, score in scores.items() if score == points]
            return ("Tie · " if len(names) > 1 else "") + " / ".join(names) + f" — {points} pts"

        return {"Individual sports": winners(athletes), "Sports": winners(sports),
                "Games": winners(games), "Overall": winners(overall)}

    def export(self, form, path):
        sheet = load_workbook(TEMPLATES / FORMS[form]).active
        final = form == "Final"
        start = 6 if form == "Sports" else 7
        keys = list(SPORTS + GAMES) + list(self.extra) if final else self.events[form]
        offset = 4 if final else 6
        columns = [*keys, "Total"]
        for col, key in enumerate(columns, offset):
            if key == "Total" or key in self.extra:
                sheet.merge_cells(start_row=1, end_row=start-1, start_column=col, end_column=col)
                header = sheet.cell(1, col, self.extra.get(key, key))
                header.data_type = "s"
                header._style = copy(sheet.cell(1, offset)._style)
                sheet.column_dimensions[header.column_letter].width = 10
                sheet.cell(start, col)._style = copy(sheet.cell(start, offset)._style)
            if not final and key != "Total":
                dimension = sheet.column_dimensions[sheet.cell(start, col).column_letter]
                dimension.min = dimension.max = col
                dimension.width = 16
        # Templates include coloured headings and a styled example row.
        for rule in list(sheet.conditional_formatting):
            del sheet.conditional_formatting[str(rule.sqref)]
        for cells in sheet.iter_rows(max_row=start):
            for cell in cells:
                cell.fill = PatternFill()
                font = copy(cell.font)
                font.color = "000000"
                if cell.row == start and cell.column >= offset:
                    font.size = 11
                cell.font = font
        if final:
            rows = ((None, self.colleges[cid], scores) for cid, scores in self.scores.items())
        else:
            included = set(keys)
            rows = ((sid, (*self.colleges[cid], name, pin), self.details[sid])
                    for sid, (cid, name, pin) in self.players.items()
                    if not included.isdisjoint(self.details[sid]))
        for index, (sid, identity, scores) in enumerate(rows):
            row = start + index
            sheet.row_dimensions[row].height = sheet.row_dimensions[start].height
            points = [scores.get(key, 0) for key in keys]
            values = [index + 1, *identity, *points, sum(points)]
            for col, value in enumerate(values, 1):
                cell = sheet.cell(row, col)
                cell._style = copy(sheet.cell(start, col)._style)
                cell.value = value
                # Keep scores numeric. Reset each format because styles copy the first row.
                if not final and offset <= col < offset + len(keys):
                    position = self.positions.get((sid, columns[col - offset]))
                    cell.number_format = f'"{position} · "0" pts"' if position else '0" pts";-0" pts";0'
                if isinstance(value, str):
                    cell.data_type = "s"
        sheet.freeze_panes = sheet.cell(start, offset)
        sheet.print_title_rows = f"1:{start-1}"
        sheet.parent.save(path)
