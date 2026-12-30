import shutil
import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations


class DatabaseFoundationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test.sqlite3"
        self.migrations_dir = Path(__file__).resolve().parents[1] / "migrations"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_initial_schema_and_seed_levels(self):
        with get_connection(self.database_path) as connection:
            applied = run_migrations(connection, self.migrations_dir)
            self.assertEqual(applied, ["0001_initial_schema.sql", "0002_students_events_eligibility.sql", "0003_participant_import_batches.sql", "0004_operator_event_assignments.sql", "0005_official_event_catalogue_and_limits.sql", "0006_participant_event_preferences.sql", "0007_staff_and_fee_rules.sql", "0008_rooms_and_event_results.sql", "0009_individual_result_entries.sql", "0010_split_singles_doubles_events.sql", "0011_payment_records.sql", "0012_correct_event_catalogue_limits.sql", "0013_direct_numeric_points.sql", "0014_student_approval_status.sql", "0015_staff_approval_status.sql", "0016_confirmed_result_placements.sql", "0017_event_scoped_chest_numbers.sql", "0018_formatted_chest_identifiers.sql", "0019_revoke_unpaid_chest_numbers.sql", "0020_split_staff_singles_doubles_events.sql", "0021_staff_event_chest_numbers.sql", "0022_staff_fee_once_per_person.sql", "0023_staff_event_points.sql", "0024_student_global_chest_numbers.sql", "0025_staff_position_results.sql", "0026_staff_date_of_birth.sql", "0027_staff_team_event_settings.sql", "0028_payment_voiding.sql", "0029_student_entry_details.sql", "0030_student_mobile_text.sql", "0031_student_event_names.sql", "0032_manual_student_event_choices.sql", "0033_detailed_form_dob.sql"])
            rows = connection.execute("SELECT code FROM competition_levels ORDER BY id").fetchall()
            self.assertEqual([row["code"] for row in rows], ["REGIONAL", "STATE"])
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='colleges'").fetchone())
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='event_assignments'").fetchone())
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='legacy_event_registrations'").fetchone())
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='participant_event_preferences'").fetchone())
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='staff_members'").fetchone())
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM staff_events").fetchone()[0], 13)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM staff_event_participation_limits").fetchone()[0], 13)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM fee_rules").fetchone()[0], 5)
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='accommodation_rooms'").fetchone())
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='room_allocations'").fetchone())
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='event_results'").fetchone())
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='event_result_participants'").fetchone())
            self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='event_result_entries'").fetchone())
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 45)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM event_participation_limits").fetchone()[0], 45)
            athletics_limits = connection.execute(
                "SELECT gender_category, event_group, max_total FROM college_category_limits ORDER BY gender_category, event_group"
            ).fetchall()
            self.assertEqual(
                [(row["gender_category"], row["event_group"], row["max_total"]) for row in athletics_limits],
                [("Female", "INDIVIDUAL", 18), ("Female", "RELAY", 4),
                 ("Male", "INDIVIDUAL", 22), ("Male", "RELAY", 8)],
            )
            self.assertIsNotNone(connection.execute(
                "SELECT id FROM events WHERE event_code='game-b-kabaddi' AND chest_short_code='kbd'"
            ).fetchone())
            ball_badminton = connection.execute(
                """SELECT l.max_on_field, l.max_substitutes
                   FROM event_participation_limits l JOIN events e ON e.id=l.event_id
                   WHERE e.event_code='game-b-ball-badminton'"""
            ).fetchone()
            self.assertEqual((ball_badminton["max_on_field"], ball_badminton["max_substitutes"]), (5, 5))
            table_tennis = connection.execute(
                """SELECT l.max_on_field, l.max_substitutes
                   FROM event_participation_limits l JOIN events e ON e.id=l.event_id
                   WHERE e.event_code='game-b-table-tennis'"""
            ).fetchone()
            self.assertEqual((table_tennis["max_on_field"], table_tennis["max_substitutes"]), (3, 0))

            split_events = connection.execute(
                """SELECT event_code, is_active FROM events
                   WHERE event_code IN (
                     'game-b-table-tennis','game-g-table-tennis',
                     'game-b-badminton','game-g-badminton',
                     'game-b-table-tennis-singles','game-b-table-tennis-doubles',
                     'game-g-table-tennis-singles','game-g-table-tennis-doubles',
                     'game-b-badminton-singles','game-b-badminton-doubles',
                     'game-g-badminton-singles','game-g-badminton-doubles'
                   ) ORDER BY event_code"""
            ).fetchall()
            self.assertEqual(sum(row["is_active"] for row in split_events), 8)
            self.assertEqual(len(split_events), 12)
            racket_limits = connection.execute(
                """SELECT e.event_code, l.max_on_field, l.max_substitutes
                   FROM events e JOIN event_participation_limits l ON l.event_id=e.id
                   WHERE e.event_code LIKE '%-table-tennis-%'
                      OR e.event_code LIKE '%-badminton-%'
                   ORDER BY e.event_code"""
            ).fetchall()
            self.assertEqual(len(racket_limits), 8)
            self.assertTrue(all(row["max_substitutes"] == 0 for row in racket_limits))
            self.assertEqual(
                {row["event_code"]: row["max_on_field"] for row in racket_limits},
                {
                    "game-b-table-tennis-singles": 1, "game-b-table-tennis-doubles": 2,
                    "game-g-table-tennis-singles": 1, "game-g-table-tennis-doubles": 2,
                    "game-b-badminton-singles": 1, "game-b-badminton-doubles": 2,
                    "game-g-badminton-singles": 1, "game-g-badminton-doubles": 2,
                },
            )

    def test_official_event_capacities_match_guidelines_pages_8_and_14(self):
        with get_connection(self.database_path) as connection:
            run_migrations(connection, self.migrations_dir)
            rows = connection.execute(
                """SELECT e.event_code, l.max_on_field, l.max_substitutes
                   FROM events e
                   JOIN event_participation_limits l ON l.event_id=e.id
                   WHERE e.is_active=1
                   ORDER BY e.event_code"""
            ).fetchall()
            limits = {
                row["event_code"]: (row["max_on_field"], row["max_substitutes"])
                for row in rows
            }

            expected_games = {
                "game-b-chess": (1, 0),
                "game-g-chess": (1, 0),
                "game-b-volleyball": (6, 6),
                "game-g-volleyball": (6, 6),
                "game-b-kabaddi": (7, 5),
                "game-g-kabaddi": (7, 5),
                "game-b-ball-badminton": (5, 5),
                "game-b-kho-kho": (9, 3),
                "game-g-kho-kho": (9, 3),
                "game-b-cricket": (11, 4),
                "game-b-table-tennis-singles": (1, 0),
                "game-b-table-tennis-doubles": (2, 0),
                "game-g-table-tennis-singles": (1, 0),
                "game-g-table-tennis-doubles": (2, 0),
                "game-b-badminton-singles": (1, 0),
                "game-b-badminton-doubles": (2, 0),
                "game-g-badminton-singles": (1, 0),
                "game-g-badminton-doubles": (2, 0),
            }
            for event_code, expected in expected_games.items():
                with self.subTest(event_code=event_code):
                    self.assertEqual(limits[event_code], expected)

            athletics = {
                code: capacity for code, capacity in limits.items()
                if code.startswith("ath-")
            }
            self.assertEqual(len(athletics), 23)
            for event_code, capacity in athletics.items():
                expected = (4, 0) if event_code.endswith(("100x4", "400x4")) else (2, 0)
                with self.subTest(event_code=event_code):
                    self.assertEqual(capacity, expected)

            # The old combined racket-sport catalogue rows remain inactive for
            # historical references; the active singles/doubles rows carry the
            # official 1-player and 2-player team compositions from page 14.
            inactive = connection.execute(
                """SELECT COUNT(*) FROM events
                   WHERE is_active=0 AND event_code IN (
                     'game-b-table-tennis','game-g-table-tennis',
                     'game-b-badminton','game-g-badminton'
                   )"""
            ).fetchone()[0]
            self.assertEqual(inactive, 4)

    def test_missing_migrations_fail_without_creating_schema(self):
        missing_dir = Path(self.temp_dir.name) / "missing_migrations"
        missing_dir.mkdir()
        with get_connection(self.database_path) as connection:
            with self.assertRaisesRegex(RuntimeError, "No database migration files"):
                run_migrations(connection, missing_dir)
            self.assertIsNone(connection.execute(
                "SELECT name FROM sqlite_master WHERE name='schema_migrations'"
            ).fetchone())

    def test_migrations_are_idempotent(self):
        with get_connection(self.database_path) as connection:
            self.assertEqual(len(run_migrations(connection, self.migrations_dir)), 33)
            self.assertEqual(run_migrations(connection, self.migrations_dir), [])


    def test_assignment_migration_preserves_legacy_rows_and_copies_only_approved(self):
        partial_dir = Path(self.temp_dir.name) / "first_three_migrations"
        partial_dir.mkdir()
        for migration in sorted(self.migrations_dir.glob("000[1-3]_*.sql")):
            shutil.copy2(migration, partial_dir / migration.name)

        with get_connection(self.database_path) as connection:
            run_migrations(connection, partial_dir)
            college_id = connection.execute(
                "INSERT INTO colleges (college_code, name) VALUES ('010', 'Test College')"
            ).lastrowid
            student_id = connection.execute(
                """INSERT INTO students (college_id, pin_number, participant_name)
                   VALUES (?, 'PIN-001', 'Student One')""",
                (college_id,),
            ).lastrowid
            level_id = connection.execute(
                "SELECT id FROM competition_levels WHERE code='REGIONAL'"
            ).fetchone()["id"]
            approved_event = connection.execute(
                """INSERT INTO events (event_code, event_name, sport_type, event_type)
                   VALUES ('100M', '100 Metres', 'athletics', 'track')"""
            ).lastrowid
            pending_event = connection.execute(
                """INSERT INTO events (event_code, event_name, sport_type, event_type)
                   VALUES ('200M', '200 Metres', 'athletics', 'track')"""
            ).lastrowid
            connection.execute(
                """INSERT INTO event_registrations
                   (student_id, event_id, competition_level_id, registration_status)
                   VALUES (?, ?, ?, 'APPROVED')""",
                (student_id, approved_event, level_id),
            )
            connection.execute(
                """INSERT INTO event_registrations
                   (student_id, event_id, competition_level_id, registration_status)
                   VALUES (?, ?, ?, 'PENDING')""",
                (student_id, pending_event, level_id),
            )
            run_migrations(connection, self.migrations_dir)
            assigned = connection.execute("SELECT event_id FROM event_assignments").fetchall()
            legacy_count = connection.execute(
                "SELECT COUNT(*) FROM legacy_event_registrations"
            ).fetchone()[0]
            self.assertEqual([row["event_id"] for row in assigned], [approved_event])
            self.assertEqual(legacy_count, 2)

    def test_foreign_keys_enabled(self):
        with get_connection(self.database_path) as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
