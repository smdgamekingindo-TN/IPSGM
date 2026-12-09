import shutil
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

    def test_staff_service_applies_missing_staff_event_migration_on_existing_database(self):
        stale_path = Path(self.temp_dir.name) / "stale.sqlite3"
        stale_context = get_connection(stale_path)
        stale_connection = stale_context.__enter__()
        partial_dir = Path(self.temp_dir.name) / "migrations_through_0019"
        partial_dir.mkdir()
        migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
        for migration in sorted(migrations_dir.glob("[0-9]*.sql")):
            if migration.name >= "0020_split_staff_singles_doubles_events.sql":
                continue
            shutil.copy2(migration, partial_dir / migration.name)
        run_migrations(stale_connection, partial_dir)
        stale_connection.execute(
            "INSERT INTO colleges (college_code, name) VALUES ('011', 'Older Database College')"
        )
        # Instantiating the service upgrades the old database before event lookup.
        service = StaffService(stale_connection)
        event = service.find_staff_event("Badminton", "Male")
        self.assertIsNotNone(event)
        self.assertEqual(event["event_code"], "staff-men-badminton-singles")
        applied = stale_connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version='0020_split_staff_singles_doubles_events.sql'"
        ).fetchone()
        self.assertIsNotNone(applied)
        stale_context.__exit__(None, None, None)

    def test_staff_aliases_resolve_to_official_singles_and_doubles(self):
        service = StaffService(self.connection)
        cases = {
            "Badminton Singles": "staff-men-badminton-singles",
            "Badminton Single": "staff-men-badminton-singles",
            "Badminton Singles": "staff-men-badminton-singles",
            "Baddy": "staff-men-badminton-singles",
            "Badminton Double": "staff-men-badminton-doubles",
            "Badminton Doubles": "staff-men-badminton-doubles",
            "Table Tennis Singles": "staff-men-table-tennis-singles",
            "TT": "staff-men-table-tennis-singles",
            "Ping Pong": "staff-men-table-tennis-singles",
            "Table Tennis Doubles": "staff-men-table-tennis-doubles",
        }
        for label, expected_code in cases.items():
            with self.subTest(label=label):
                event = service.find_staff_event(label, "Men")
                self.assertIsNotNone(event)
                self.assertEqual(event["event_code"], expected_code)

    def test_staff_catalogue_repairs_missing_events_even_when_migration_is_marked_applied(self):
        self.connection.execute(
            "DELETE FROM staff_event_participation_limits WHERE staff_event_id IN "
            "(SELECT id FROM staff_events WHERE event_code='staff-men-badminton-singles')"
        )
        self.connection.execute(
            "DELETE FROM staff_events WHERE event_code='staff-men-badminton-singles'"
        )
        service = StaffService(self.connection)
        event = service.find_staff_event("Badminton Singles", "Male")
        self.assertIsNotNone(event)
        limit = self.connection.execute(
            "SELECT max_on_field,max_substitutes FROM staff_event_participation_limits WHERE staff_event_id=?",
            (event["id"],),
        ).fetchone()
        self.assertEqual(tuple(limit), (3, 0))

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

    def test_plain_racket_sport_name_resolves_to_singles_and_doubles(self):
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

    def test_combined_generic_games_resolve_to_four_singles_and_doubles_events(self):
        service = StaffService(self.connection)
        resolved = []
        for label in service.split_staff_game_labels("Table Tennis, Badminton"):
            resolved.extend(service.find_staff_events(label, "Male"))
        self.assertEqual(len(resolved), 4)
        self.assertEqual(
            {row["event_name"] for row in resolved},
            {
                "Table Tennis Singles", "Table Tennis Doubles",
                "Badminton Singles", "Badminton Doubles",
            },
        )

    def test_legacy_combined_staff_events_are_inactive_but_retained(self):
        rows = self.connection.execute(
            "SELECT event_code, is_active FROM staff_events WHERE event_code IN "
            "('staff-men-table-tennis','staff-men-badminton','staff-women-table-tennis','staff-women-badminton')"
        ).fetchall()
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(row["is_active"] == 0 for row in rows))


if __name__ == "__main__":
    unittest.main()
