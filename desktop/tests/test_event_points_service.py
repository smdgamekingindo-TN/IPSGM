import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.event_points_service import EventPointsService


class EventPointsServiceTests(unittest.TestCase):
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

    def test_team_roster_contributes_one_college_award(self):
        ids = [
            self.add_assignment(self.college_id, "game-b-kabaddi", "P01"),
            self.add_assignment(self.college_id, "game-b-kabaddi", "P02"),
        ]
        for assignment_id in ids:
            self.service.record_result(assignment_id=assignment_id, place=1)
        entries = self.service.participant_points(competition_level="Regional")
        self.assertEqual(len(entries), 2)
        self.assertEqual([row["points"] for row in entries], [10, 10])
        standings = self.service.college_standings(competition_level="Regional")
        self.assertEqual(standings[0]["total_points"], 10)
        self.assertEqual(standings[0]["student_event_awards"], 1)

    def test_relay_roster_contributes_one_college_award(self):
        ids = [
            self.add_assignment(self.college_id, "ath-b-100x4", "L01"),
            self.add_assignment(self.college_id, "ath-b-100x4", "L02"),
            self.add_assignment(self.college_id, "ath-b-100x4", "L03"),
            self.add_assignment(self.college_id, "ath-b-100x4", "L04"),
        ]
        self.service.record_results(assignment_ids=ids, place=1)
        standings = self.service.college_standings(competition_level="Regional")
        self.assertEqual(standings[0]["total_points"], 5)
        self.assertEqual(standings[0]["student_event_awards"], 1)

    def test_two_students_from_same_college_can_place_in_same_individual_event(self):
        first = self.add_assignment(self.college_id, "ath-b-100m", "R01")
        second = self.add_assignment(self.college_id, "ath-b-100m", "R02")
        self.service.record_result(assignment_id=first, place=1)
        self.service.record_result(assignment_id=second, place=3)
        standings = self.service.college_standings(sport_type="athletics")
        self.assertEqual(standings[0]["total_points"], 7)

    def test_fourth_place_for_sports_requires_tie(self):
        assignment_id = self.add_assignment(self.college_id, "ath-b-100m", "R04")
        with self.assertRaisesRegex(ValueError, "only in case of a tie"):
            self.service.record_result(assignment_id=assignment_id, place=4)
        self.service.record_result(assignment_id=assignment_id, place=4, tied=True)
        self.assertEqual(self.service.participant_points()[0]["points"], 1)

    def test_games_fourth_place_is_rejected(self):
        assignment_id = self.add_assignment(self.college_id, "game-b-kabaddi", "G04")
        with self.assertRaisesRegex(ValueError, "does not award fourth-place"):
            self.service.record_result(assignment_id=assignment_id, place=4)

    def test_inactive_assignment_result_is_excluded_from_results_and_standings(self):
        assignment_id = self.add_assignment(self.college_id, "game-b-kabaddi", "P19")
        self.service.record_result(assignment_id=assignment_id, place=1)
        self.connection.execute(
            "UPDATE event_assignments SET is_active=0 WHERE id=?",
            (assignment_id,),
        )
        self.assertEqual(self.service.list_event_results(), [])
        self.assertEqual(self.service.college_standings(), [])

    def test_batch_result_save_rolls_back_every_row_on_failure(self):
        valid_assignment = self.add_assignment(self.college_id, "game-b-kabaddi", "P21")
        with self.assertRaisesRegex(ValueError, "active participant assignment"):
            self.service.record_results(
                assignment_ids=[valid_assignment, 999999],
                place=1,
            )
        count = self.connection.execute(
            "SELECT COUNT(*) FROM event_result_entries"
        ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_batch_result_save_rejects_duplicate_assignment_ids(self):
        assignment_id = self.add_assignment(self.college_id, "game-b-kabaddi", "P22")
        with self.assertRaisesRegex(ValueError, "only be selected once"):
            self.service.record_results(
                assignment_ids=[assignment_id, assignment_id],
                place=1,
            )
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM event_result_entries").fetchone()[0],
            0,
        )

    def test_editing_result_updates_only_that_participant(self):
        first = self.add_assignment(self.college_id, "game-b-kabaddi", "P11")
        second = self.add_assignment(self.other_college_id, "game-b-kabaddi", "P12")
        self.service.record_result(assignment_id=first, place=1)
        self.service.record_result(assignment_id=second, place=2)
        self.service.record_result(assignment_id=first, place=3)
        points = self.service.participant_points()
        self.assertEqual(len(points), 2)
        self.assertEqual({row["pin_number"]: row["points"] for row in points}, {"P11": 3, "P12": 5})


if __name__ == "__main__":
    unittest.main()
