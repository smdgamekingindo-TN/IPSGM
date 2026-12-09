import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.participant_import_service import ParticipantImportService


class ParticipantImportEventPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.context = get_connection(Path(self.temp_dir.name) / "import.sqlite3")
        self.connection = self.context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.college_id = self.connection.execute(
            "INSERT INTO colleges (college_code, name) VALUES ('010', 'Test Polytechnic')"
        ).lastrowid
        self.service = ParticipantImportService(self.connection)

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def test_import_preserves_and_matches_official_event_choices(self):
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Boys",
            records=[{
                "pin_number": "26010-CM-001",
                "participant_name": "Student One",
                "gender": "Male",
                "event_name": "Kabaddi; 100 Mts",
            }],
        )
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["event_preferences"], {"matched": 2, "unmatched": 0})
        preferences = self.service.list_event_preferences()
        self.assertEqual(len(preferences), 2)
        self.assertTrue(all(row["match_status"] == "MATCHED" for row in preferences))
        self.assertEqual(
            {row["event_name"] for row in preferences},
            {"Kabaddi", "100 Metres"},
        )

    def test_relay_spelling_with_x4_matches_official_event(self):
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Boys",
            records=[{
                "pin_number": "26010-CM-004",
                "participant_name": "Relay Student",
                "gender": "Male",
                "sports": "100M x 4 Relay",
            }],
        )
        self.assertEqual(result["event_preferences"], {"matched": 1, "unmatched": 0})
        preference = self.service.list_event_preferences()[0]
        self.assertEqual(preference["event_name"], "100m × 4 Relay")
        self.assertEqual(preference["match_status"], "MATCHED")

    def test_unrecognized_event_choice_is_preserved_for_manual_review(self):
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Boys",
            records=[{
                "pin_number": "26010-CM-002",
                "participant_name": "Student Two",
                "gender": "Male",
                "event_name": "Unknown Local Event",
            }],
        )
        self.assertEqual(result["event_preferences"], {"matched": 0, "unmatched": 1})
        preference = self.service.list_event_preferences()[0]
        self.assertEqual(preference["source_event_name"], "Unknown Local Event")
        self.assertEqual(preference["match_status"], "UNMATCHED")
        self.assertIsNone(preference["event_id"])

    def test_existing_participant_import_can_add_event_choices_without_overwriting_identity(self):
        self.connection.execute(
            """INSERT INTO students (college_id, pin_number, participant_name, gender)
               VALUES (?, '26010-CM-003', 'Original Name', 'Male')""",
            (self.college_id,),
        )
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="updated.xlsx",
            source_sheet="Boys",
            records=[{
                "pin_number": "26010-CM-003",
                "participant_name": "Different Name",
                "gender": "Male",
                "event_name": "Chess",
            }],
        )
        self.assertEqual(result["inserted"], 0)
        self.assertEqual(len(result["duplicates"]), 1)
        participant = self.connection.execute(
            "SELECT participant_name FROM students WHERE pin_number='26010-CM-003'"
        ).fetchone()
        self.assertEqual(participant["participant_name"], "Original Name")
        self.assertEqual(self.service.list_event_preferences()[0]["event_name"], "Chess")


if __name__ == "__main__":
    unittest.main()
