import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from openpyxl import load_workbook

from ipsgm.services.championship import Championship, FORMS
from ipsgm.services.event_points_service import EventPointsService
from ipsgm.services.points_workbook_export_service import PointsWorkbookExportService


class EventPointsServiceTests(unittest.TestCase):
    def test_winners_workbook(self):
        from ipsgm.services.winners_export import export_winners
        for pin, event, place, tie in [
            ("01", "ath-b-100m", 1, False), ("02", "ath-b-100m", 2, False),
            ("03", "ath-b-100m", 3, False), ("04", "game-b-kabaddi", 1, False),
            ("05", "game-b-kabaddi", 1, False), ("06", "game-b-chess", 1, True),
        ]:
            aid = self.add_assignment(self.other_college_id if place == 2 else self.college_id, event, pin)
            self.service.record_placements(assignment_ids=[aid], place=place, tied=tie)
        self.connection.execute("UPDATE students SET approval_status='APPROVED'")
        path = Path(self.temp_dir.name) / "results.xlsx"
        export_winners(self.connection, "Regional", path)
        book = load_workbook(path)
        self.assertFalse(any(c.fill.patternType for sheet in book for row in sheet for c in row))
        sports = next(r for r in book["Sports"].values if "Player 01" in str(r))
        self.assertEqual(sports[1:], ("1st", "Test College", "010", "01", "Player 01"))
        runner = next(r for r in book["Sports"].values if "Player 02" in str(r))
        self.assertEqual(runner[1], "2nd")
        self.assertEqual(runner[3:], ("020", "02", "Player 02"))
        self.assertNotIn("Player 03", str(list(book["Sports"].values)))
        self.assertEqual(tuple(book["Games"].values)[1], ("Event", "1st", "2nd"))
        games = {r[0]: r[1:] for r in book["Games"].values}
        self.assertEqual(games["Kabaddi"], ("Test College", "—"))
        self.assertEqual(games["Chess"], ("—", "—"))
        book.close()
        export_winners(self.connection, "State", path)
        book = load_workbook(path)
        self.assertFalse(any("Player" in str(r) for sheet in book for r in sheet.values))
        book.close()

    def test_corrected_places_and_manual_scores(self):
        from ipsgm.services.winners_export import export_winners
        path = Path(self.temp_dir.name) / "places.xlsx"
        for form, event, start, points in (
            ("Sports", "ath-b-100m", 6, [3, 2]),
            ("Games", "game-b-volleyball", 7, [5, 3]),
        ):
            ids = [self.add_assignment(cid, event, form + str(i))
                   for i, cid in enumerate((self.college_id, self.other_college_id))]
            self.connection.execute("UPDATE students SET approval_status='APPROVED'")
            for aid, place in zip(ids, (2, 3)):
                self.service.record_placements(assignment_ids=[aid], place=place)
            Championship(self.connection, "Regional").export(form, path)
            book = load_workbook(path)
            cells = [book.active.cell(start+i, 6) for i in range(2)]
            self.assertEqual([cell.value for cell in cells], points)
            for cell, place in zip(cells, ("2nd", "3rd")):
                self.assertIn(place, cell.number_format)
            book.close()
            self.service.record_placements(assignment_ids=[ids[0]], place=3)
            self.service.record_score(assignment_id=ids[1], points=points[0])
            export_winners(self.connection, "Regional", path)
            book = load_workbook(path)
            self.assertNotIn("College", str(list(book[form].values)[2:]))
            book.close()
            results = {r["assignment_id"]: r for r in self.service.list_event_results()}
            self.assertIsNone(results[ids[1]]["place"])

    def test_championship_forms(self):
        for cid, event, pin, points in (
            (self.college_id, "ath-b-100m", "01", 5),
            (self.college_id, "ath-b-100m", "02", 2),
            (self.college_id, "game-b-kabaddi", "03", 5),
            (self.college_id, "game-b-kabaddi", "04", 5),
            (self.other_college_id, "ath-b-100m", "05", 15),
        ):
            assignment = self.add_assignment(cid, event, pin)
            self.service.record_score(assignment_id=assignment, points=points)
        self.connection.execute("UPDATE students SET approval_status='APPROVED'")
        report = Championship(self.connection, "Regional")
        self.assertIn("010 · Test College — 12 pts", report.leaders()["Overall"])
        self.assertIn("020", report.leaders()["Sports"])
        self.assertFalse(Championship(self.connection, "State").players)
        for form, cells in {
            "Final": {"B7":"010", "D7":7, "S7":5, "D8":15, "S8":0, "U6":"Singles"},
            "Sports": {"B6":"010", "E6":"01", "F6":5, "F7":2, "F8":15},
            "Games": {"B7":"010", "E7":"03", "H7":5, "H8":5, "K6":"Doubles"},
        }.items():
            path = Path(self.temp_dir.name) / FORMS[form]
            report.export(form, path)
            sheet = load_workbook(path).active
            self.assertFalse(any(c.fill.patternType for row in sheet for c in row))
            self.assertFalse(len(sheet.conditional_formatting))
            self.assertEqual(sheet.cell(1, sheet.max_column).value, "Total")
            start = 6 if form == "Sports" else 7
            for row in sheet.iter_rows(min_row=start, values_only=True):
                self.assertNotIn(None, row)
                self.assertEqual(row[-1], sum(row[3 if form == "Final" else 5:-1]))
            for cell, expected in cells.items():
                self.assertEqual(sheet[cell].value, expected, (form, cell))

    def test_category_exports_preserve_college_order(self):
        for event, scores in (("ath-b-100m", [1, 5, 5]), ("game-b-chess", [2, 1, 3])):
            for i, score in enumerate(scores):
                aid = self.add_assignment(self.college_id, event, event[-1] + str(i))
                self.service.record_score(assignment_id=aid, points=score)
        self.connection.execute("UPDATE students SET approval_status='APPROVED'")
        report = Championship(self.connection, "Regional")
        for form, start, numbers, totals in (("Sports", 6, [1, 2, 3], [1, 5, 5]),
                                           ("Games", 7, [1, 2, 3], [2, 1, 3])):
            path = Path(self.temp_dir.name) / FORMS[form]
            report.export(form, path)
            book = load_workbook(path)
            self.assertNotEqual(book.active["A1"].value, "Rank")
            rows = list(book.active.values)[start-1:]
            self.assertEqual([r[0] for r in rows], numbers)
            self.assertEqual([r[-1] for r in rows], totals)
            book.close()

    def test_individual_fourth_place_breaks_tie(self):
        a = self.add_assignment(self.college_id, "ath-b-100m", "11")
        b = self.add_assignment(self.other_college_id, "ath-b-200m", "12")
        self.connection.execute("UPDATE students SET approval_status='APPROVED'")
        for assignment in (a, b):
            self.service.record_score(assignment_id=assignment, points=1)
        def result():
            return Championship(self.connection, "Regional").leaders()["Individual sports"]
        self.assertIn("Tie", result())
        self.service.record_placements(assignment_ids=[a], place=4, tied=True)
        self.assertIn("Player 11", result())
        self.assertNotIn("Player 12", result())

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.context = get_connection(Path(self.temp_dir.name) / "points.sqlite3")
        self.connection = self.context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.college_id = self.connection.execute(
            "INSERT INTO colleges (college_code,name) VALUES ('010','Test College')"
        ).lastrowid
        self.other_college_id = self.connection.execute(
            "INSERT INTO colleges (college_code,name) VALUES ('020','Other College')"
        ).lastrowid
        self.level_id = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code='REGIONAL'"
        ).fetchone()["id"]
        self.service = EventPointsService(self.connection)
        self._payment_guard = self.service._require_student_payment
        # These score-calculation tests use synthetic unpaid participants;
        # payment enforcement has its own dedicated test below.
        self.service._require_student_payment = lambda assignment_id: None

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def add_assignment(self, college_id, event_code, pin):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code=?", (event_code,)
        ).fetchone()["id"]
        student_id = self.connection.execute(
            """INSERT INTO students (college_id,pin_number,participant_name,gender)
               VALUES (?,?,?,'Male')""",
            (college_id, pin, f"Player {pin}"),
        ).lastrowid
        return self.connection.execute(
            """INSERT INTO event_assignments
               (student_id,event_id,competition_level_id,chest_number)
               VALUES (?,?,?,?)""",
            (student_id, event_id, self.level_id, f"010-{event_code[-3:]}-{pin[-2:]}"),
        ).lastrowid


    def test_unpaid_student_cannot_receive_points(self):
        self.service._require_student_payment = self._payment_guard
        assignment_id = self.add_assignment(
            self.college_id, "game-b-kabaddi", "26010-CM-999"
        )
        with self.assertRaisesRegex(ValueError, "payment must be fully paid"):
            self.service.record_score(assignment_id=assignment_id, points=5)

    def test_approved_imported_preferences_are_materialized_for_points_entry(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        student_id = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, approval_status)
               VALUES (?, '26010-CM-100', 'Approved Kabaddi Player', 'Male', 'APPROVED')""",
            (self.college_id,),
        ).lastrowid
        batch_id = "approved-preference-batch"
        self.connection.execute(
            """INSERT INTO import_batches
               (id, college_id, source_file, source_sheet, status, total_rows,
                inserted_rows, duplicate_rows, invalid_rows)
               VALUES (?, ?, 'students.xlsx', 'Students', 'COMPLETED', 1, 1, 0, 0)""",
            (batch_id, self.college_id),
        )
        self.connection.execute(
            """INSERT INTO participant_event_preferences
               (student_id, import_batch_id, source_event_name, event_id, match_status)
               VALUES (?, ?, 'Games: Kabaddi', ?, 'MATCHED')""",
            (student_id, batch_id, event_id),
        )
        self.assertEqual(
            self.service.sync_approved_event_preferences(competition_level="Regional"), 1
        )
        self.assertEqual(
            self.service.sync_approved_event_preferences(competition_level="Regional"), 0
        )
        rows = self.connection.execute(
            """SELECT a.event_id, cl.code FROM event_assignments a
               JOIN competition_levels cl ON cl.id=a.competition_level_id
               WHERE a.student_id=?""",
            (student_id,),
        ).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["event_id"], event_id)
        self.assertEqual(rows[0]["code"], "REGIONAL")

    def test_pending_imported_preferences_are_not_materialized(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        student_id = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, approval_status)
               VALUES (?, '26010-CM-101', 'Pending Kabaddi Player', 'Male', 'PENDING')""",
            (self.college_id,),
        ).lastrowid
        batch_id = "pending-preference-batch"
        self.connection.execute(
            """INSERT INTO import_batches
               (id, college_id, source_file, source_sheet, status, total_rows,
                inserted_rows, duplicate_rows, invalid_rows)
               VALUES (?, ?, 'students.xlsx', 'Students', 'COMPLETED', 1, 1, 0, 0)""",
            (batch_id, self.college_id),
        )
        self.connection.execute(
            """INSERT INTO participant_event_preferences
               (student_id, import_batch_id, source_event_name, event_id, match_status)
               VALUES (?, ?, 'Games: Kabaddi', ?, 'MATCHED')""",
            (student_id, batch_id, event_id),
        )
        self.assertEqual(
            self.service.sync_approved_event_preferences(competition_level="Regional"), 0
        )

    def test_sports_tie_awards_one_point(self):
        assignment = self.add_assignment(self.college_id, "ath-b-100m", "TIE01")
        self.service.record_placements(assignment_ids=[assignment], place=4, tied=True)
        row = self.service.list_event_results()[0]
        self.assertEqual((row["place"], row["tied"], row["points"]), (4, 1, 1))

    def test_games_tie_awards_zero_points(self):
        assignment = self.add_assignment(self.college_id, "game-b-kabaddi", "TIE02")
        self.service.record_placements(assignment_ids=[assignment], place=1, tied=True)
        row = self.service.list_event_results()[0]
        self.assertEqual((row["place"], row["tied"], row["points"]), (1, 1, 0))

    def test_team_points_are_counted_once_per_college_event(self):
        assignments = [
            self.add_assignment(self.college_id, "game-b-kabaddi", f"TEAM{index}")
            for index in range(1, 4)
        ]
        self.service.record_placements(assignment_ids=assignments, place=1)
        standings = self.service.college_standings(competition_level="Regional")
        self.assertEqual(standings[0]["total_points"], 10)
        self.assertEqual(standings[0]["student_event_awards"], 3)

    def test_numeric_score_is_saved_for_individual_student(self):
        assignment = self.add_assignment(self.college_id, "ath-b-100m", "P01")
        self.service.record_score(assignment_id=assignment, points=17)
        row = self.service.participant_points(competition_level="Regional")[0]
        self.assertEqual(row["points"], 17)
        self.assertEqual(row["participant_name"], "Player P01")

    def test_editing_score_updates_only_selected_student(self):
        first = self.add_assignment(self.college_id, "ath-b-100m", "P01")
        second = self.add_assignment(self.other_college_id, "ath-b-100m", "P02")
        self.service.record_score(assignment_id=first, points=12)
        self.service.record_score(assignment_id=second, points=8)
        self.service.record_score(assignment_id=first, points=21)
        scores = {row["pin_number"]: row["points"] for row in self.service.participant_points()}
        self.assertEqual(scores, {"P01": 21, "P02": 8})

    def test_college_standings_sum_entered_student_scores(self):
        first = self.add_assignment(self.college_id, "game-b-chess", "P01")
        second = self.add_assignment(self.college_id, "game-b-chess", "P02")
        other = self.add_assignment(self.other_college_id, "game-b-chess", "P03")
        self.service.record_score(assignment_id=first, points=10)
        self.service.record_score(assignment_id=second, points=7)
        self.service.record_score(assignment_id=other, points=15)
        standings = self.service.college_standings(competition_level="Regional")
        self.assertEqual(standings[0]["college_id"], self.college_id)
        self.assertEqual(standings[0]["total_points"], 17)
        self.assertEqual(standings[0]["student_event_awards"], 2)
        self.assertEqual(standings[1]["college_id"], self.other_college_id)
        self.assertEqual(standings[1]["total_points"], 15)

    def test_college_standings_filters_individual_and_relay_groups(self):
        individual = self.add_assignment(self.college_id, "ath-b-100m", "P01")
        relay = self.add_assignment(self.college_id, "ath-b-100x4", "P02")
        self.service.record_score(assignment_id=individual, points=5)
        self.service.record_score(assignment_id=relay, points=8)
        individual_rows = self.service.college_standings(event_group="INDIVIDUAL")
        relay_rows = self.service.college_standings(event_group="RELAY")
        self.assertEqual(individual_rows[0]["total_points"], 5)
        self.assertEqual(relay_rows[0]["total_points"], 8)

    def test_fractional_points_are_rejected_without_truncation(self):
        assignment = self.add_assignment(self.college_id, "ath-b-100m", "P01")
        with self.assertRaisesRegex(ValueError, "whole number"):
            self.service.record_score(assignment_id=assignment, points=12.5)
        with self.assertRaisesRegex(ValueError, "whole number"):
            self.service.record_score(assignment_id=assignment, points="12.5")

    def test_negative_points_are_rejected(self):
        assignment = self.add_assignment(self.college_id, "ath-b-100m", "P01")
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            self.service.record_score(assignment_id=assignment, points=-1)

    def test_inactive_assignment_cannot_receive_a_result(self):
        assignment = self.add_assignment(self.college_id, "game-b-kabaddi", "P04")
        self.connection.execute(
            "UPDATE event_assignments SET is_active=0 WHERE id=?", (assignment,)
        )
        with self.assertRaisesRegex(ValueError, "active participant assignment"):
            self.service.record_result(assignment_id=assignment, place=1)

    def test_inactive_assignment_is_excluded_from_results_and_standings(self):
        assignment = self.add_assignment(self.college_id, "game-b-kabaddi", "P01")
        self.service.record_score(assignment_id=assignment, points=9)
        self.connection.execute(
            "UPDATE event_assignments SET is_active=0 WHERE id=?", (assignment,)
        )
        self.assertEqual(self.service.list_event_results(), [])
        self.assertEqual(self.service.college_standings(), [])


    def test_staff_event_numeric_score_is_saved_and_editable(self):
        staff_event_id = self.connection.execute(
            "SELECT id FROM staff_events WHERE is_active=1 ORDER BY id LIMIT 1"
        ).fetchone()["id"]
        staff_id = self.connection.execute(
            """INSERT INTO staff_members
               (college_id, staff_code, full_name, staff_category, approval_status)
               VALUES (?, 'T001', 'Staff One', 'PARTICIPATING_FACULTY', 'APPROVED')""",
            (self.college_id,),
        ).lastrowid
        assignment_id = self.connection.execute(
            """INSERT INTO staff_event_assignments
               (staff_id, staff_event_id, competition_level_id)
               VALUES (?, ?, ?)""",
            (staff_id, staff_event_id, self.level_id),
        ).lastrowid
        self.service.record_staff_score(assignment_id=assignment_id, points=12)
        self.service.record_staff_score(assignment_id=assignment_id, points=18)
        result = self.service.list_staff_event_results(
            competition_level="Regional", event_id=staff_event_id,
            college_id=self.college_id,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["points"], 18)
        self.assertEqual(result[0]["participant_name"], "Staff One")

    def test_staff_position_entry_records_place_and_tie_points(self):
        staff_event_id = self.connection.execute(
            "SELECT id FROM staff_events WHERE is_active=1 ORDER BY id LIMIT 1"
        ).fetchone()["id"]
        staff_id = self.connection.execute(
            """INSERT INTO staff_members
               (college_id, staff_code, full_name, staff_category)
               VALUES (?, 'T003', 'Staff Tie', 'PARTICIPATING_FACULTY')""",
            (self.college_id,),
        ).lastrowid
        assignment_id = self.connection.execute(
            """INSERT INTO staff_event_assignments
               (staff_id, staff_event_id, competition_level_id)
               VALUES (?, ?, ?)""",
            (staff_id, staff_event_id, self.level_id),
        ).lastrowid
        self.service.record_staff_placement(
            assignment_ids=[assignment_id], place=1, tied=True)
        row = self.service.list_staff_event_results()[0]
        self.assertEqual((row["place"], row["tied"], row["points"]), (1, 1, 0))

    def test_staff_team_placement_awards_one_result_to_each_team_member(self):
        staff_event_id = self.connection.execute(
            "SELECT id FROM staff_events WHERE event_code='staff-men-cricket'"
        ).fetchone()["id"]
        staff_ids = [
            self.connection.execute(
                """INSERT INTO staff_members
                   (college_id, staff_code, full_name, staff_category)
                   VALUES (?, ?, ?, 'PARTICIPATING_FACULTY')""",
                (self.college_id, f"TEAM{index}", f"Team Staff {index}"),
            ).lastrowid
            for index in (1, 2, 3)
        ]
        assignment_ids = [
            self.connection.execute(
                """INSERT INTO staff_event_assignments
                   (staff_id, staff_event_id, competition_level_id)
                   VALUES (?, ?, ?)""",
                (staff_id, staff_event_id, self.level_id),
            ).lastrowid
            for staff_id in staff_ids
        ]

        result_ids = self.service.record_staff_placement(
            assignment_ids=assignment_ids, place=1
        )
        rows = self.service.list_staff_event_results(
            competition_level="Regional", event_id=staff_event_id,
            college_id=self.college_id,
        )
        self.assertEqual(len(result_ids), 3)
        self.assertEqual(len(rows), 3)
        self.assertEqual({row["points"] for row in rows}, {10})
        self.assertEqual({row["college_id"] for row in rows}, {self.college_id})

    def test_staff_score_rejects_negative_points(self):
        staff_event_id = self.connection.execute(
            "SELECT id FROM staff_events WHERE is_active=1 ORDER BY id LIMIT 1"
        ).fetchone()["id"]
        staff_id = self.connection.execute(
            """INSERT INTO staff_members
               (college_id, staff_code, full_name, staff_category)
               VALUES (?, 'T002', 'Staff Two', 'PARTICIPATING_FACULTY')""",
            (self.college_id,),
        ).lastrowid
        assignment_id = self.connection.execute(
            """INSERT INTO staff_event_assignments
               (staff_id, staff_event_id, competition_level_id)
               VALUES (?, ?, ?)""",
            (staff_id, staff_event_id, self.level_id),
        ).lastrowid
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            self.service.record_staff_score(assignment_id=assignment_id, points=-1)


    def test_points_export_uses_detailed_import_form_layout_and_numeric_event_points(self):
        assignment_id = self.add_assignment(
            self.college_id, "game-b-kabaddi", "26010-CM-101"
        )
        self.connection.execute(
            "UPDATE students SET approval_status='APPROVED' WHERE pin_number='26010-CM-101'"
        )
        self.service.record_score(assignment_id=assignment_id, points=8)
        staff_event_id = self.connection.execute(
            "SELECT id FROM staff_events WHERE event_code='staff-men-cricket'"
        ).fetchone()["id"]
        staff_id = self.connection.execute(
            """INSERT INTO staff_members
               (college_id,staff_code,full_name,gender,staff_category,approval_status)
               VALUES (?, 'CFMS-101', 'Staff Player', 'Male',
                       'PARTICIPATING_FACULTY', 'APPROVED')""",
            (self.college_id,),
        ).lastrowid
        staff_assignment_id = self.connection.execute(
            """INSERT INTO staff_event_assignments
               (staff_id,staff_event_id,competition_level_id)
               VALUES (?,?,?)""",
            (staff_id, staff_event_id, self.level_id),
        ).lastrowid
        self.service.record_staff_score(assignment_id=staff_assignment_id, points=6)
        path = Path(self.temp_dir.name) / "points-entry.xlsx"

        result = PointsWorkbookExportService(self.connection).export(
            path, competition_level="Regional", college_id=self.college_id
        )

        workbook = load_workbook(path, data_only=True)
        try:
            sheet = workbook["010-Students"]
            self.assertEqual(result["sheets"], 2)
            self.assertEqual(result["participants"], 2)
            self.assertIn("DETAILED ENTRY FORM", sheet["A4"].value)
            self.assertIn("Test College, 010", sheet["A5"].value)
            headers = [sheet.cell(7, column).value for column in range(1, sheet.max_column + 1)]
            self.assertNotIn("Gender", headers)
            self.assertEqual(headers[:3], [
                "Sl.No", "NAME OF THE PARTICIPANT", "PIN"
            ])
            event_column = headers.index("Kabaddi") + 1
            self.assertEqual(sheet.cell(13, 2).value, "Player 26010-CM-101")
            self.assertEqual(sheet.cell(13, event_column).value, 8)

            staff_sheet = workbook["010-Staff"]
            staff_headers = [
                staff_sheet.cell(7, column).value
                for column in range(1, staff_sheet.max_column + 1)
            ]
            self.assertEqual(staff_headers[:4], [
                "Sl.No", "NAME OF THE STAFF", "STAFF CODE", "Gender"
            ])
            staff_event_column = staff_headers.index("Cricket") + 1
            self.assertEqual(staff_sheet.cell(13, 2).value, "Staff Player")
            self.assertEqual(staff_sheet.cell(13, staff_event_column).value, 6)
        finally:
            workbook.close()

if __name__ == "__main__":
    unittest.main()
