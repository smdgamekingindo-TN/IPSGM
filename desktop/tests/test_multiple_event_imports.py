import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.participant_import_service import ParticipantImportService
from ipsgm.services.staff_service import StaffService


class MultipleEventImportTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.context = get_connection(Path(self.temp_dir.name) / "events.sqlite3")
        self.connection = self.context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.college_id = self.connection.execute(
            "INSERT INTO colleges (college_code, name) VALUES ('010', 'Test Polytechnic')"
        ).lastrowid

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def test_student_multiple_sports_and_games_are_saved_as_separate_preferences(self):
        importer = ParticipantImportService(self.connection)
        result = importer.import_records(
            college_id=self.college_id,
            source_file="students.xlsx",
            source_sheet="Students",
            records=[{
                "pin_number": "26010-CM-901",
                "participant_name": "Multi Event Student",
                "gender": "Male",
                "sports": "100M, Long Jump",
                "games": "Volleyball, Chess",
            }],
        )
        self.assertEqual(result["event_preferences"], {"matched": 4, "unmatched": 0})
        preferences = importer.list_event_preferences()
        self.assertEqual(len(preferences), 4)
        self.assertTrue(all(row["match_status"] == "MATCHED" for row in preferences))
        self.assertEqual(
            {row["event_name"] for row in preferences},
            {"100 Metres", "Long Jump", "Volleyball", "Chess"},
        )

    def test_staff_singles_and_doubles_are_distinct_events_for_each_gender(self):
        service = StaffService(self.connection)
        expected = {
            ("Male", "Table Tennis Singles"): "staff-men-table-tennis-singles",
            ("Male", "Table Tennis Doubles"): "staff-men-table-tennis-doubles",
            ("Male", "Badminton Singles"): "staff-men-badminton-singles",
            ("Male", "Badminton Doubles"): "staff-men-badminton-doubles",
            ("Female", "Table Tennis Singles"): "staff-women-table-tennis-singles",
            ("Female", "Table Tennis Doubles"): "staff-women-table-tennis-doubles",
            ("Female", "Badminton Singles"): "staff-women-badminton-singles",
            ("Female", "Badminton Doubles"): "staff-women-badminton-doubles",
        }
        for (gender, label), event_code in expected.items():
            with self.subTest(gender=gender, label=label):
                event = service.find_staff_event(label, gender)
                self.assertIsNotNone(event)
                self.assertEqual(event["event_code"], event_code)

    def test_generic_racket_sport_name_assigns_both_singles_and_doubles(self):
        service = StaffService(self.connection)
        for gender in ("Male", "Female"):
            for label in ("Badminton", "Table Tennis"):
                with self.subTest(gender=gender, label=label):
                    events = service.find_staff_events(label, gender)
                    self.assertEqual(len(events), 2)
                    self.assertEqual(
                        {row["event_name"].rsplit(" ", 1)[-1] for row in events},
                        {"Singles", "Doubles"},
                    )

    def test_explicit_racket_event_assigns_only_requested_variant(self):
        service = StaffService(self.connection)
        events = service.find_staff_events("Badminton Singles", "Male")
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["event_name"].endswith("Singles"))

    def test_combined_generic_games_resolve_to_four_events(self):
        service = StaffService(self.connection)
        resolved = []
        for label in service.split_staff_game_labels("Table Tennis, Badminton"):
            resolved.extend(service.find_staff_events(label, "Male"))
        self.assertEqual(len(resolved), 4)

    def test_legacy_combined_staff_events_are_inactive_but_retained(self):
        rows = self.connection.execute(
            "SELECT event_code, is_active FROM staff_events WHERE event_code IN "
            "('staff-men-table-tennis','staff-men-badminton','staff-women-table-tennis','staff-women-badminton')"
        ).fetchall()
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(row["is_active"] == 0 for row in rows))


if __name__ == "__main__":
    unittest.main()
