import sqlite3
import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.participant_import_service import ParticipantImportService


class ParticipantImportServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "imports.sqlite3"
        self.context = get_connection(self.database_path)
        self.connection = self.context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.connection.execute(
            "INSERT INTO colleges (college_code, name) VALUES ('010', 'Test Polytechnic')"
        )
        self.college_id = self.connection.execute(
            "SELECT id FROM colleges WHERE college_code='010'"
        ).fetchone()["id"]
        self.service = ParticipantImportService(self.connection)

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def record(self, pin, name):
        return {"pin_number": pin, "participant_name": name, "gender": "Male"}

    def test_import_inserts_rows_and_creates_audit_batch(self):
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Participants",
            records=[self.record("26010-CM-001", "Student One"), self.record("26010-CM-002", "Student Two")],
        )
        self.assertEqual(result["inserted"], 2)
        self.assertEqual(result["status"], "COMPLETED")
        students = self.connection.execute("SELECT COUNT(*) FROM students").fetchone()[0]
        batches = self.connection.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0]
        self.assertEqual(students, 2)
        self.assertEqual(batches, 1)
        status = self.connection.execute(
            "SELECT regular_student, industrial_training, industrial_training_in_academic_schedule FROM students WHERE pin_number='26010-CM-001'"
        ).fetchone()
        self.assertEqual(tuple(status), (1, 0, 0))

    def test_import_preserves_explicit_industrial_training_status(self):
        row = self.record("26010-CM-003", "Industrial Trainee")
        row.update({
            "regular_student": "No",
            "industrial_training": "Yes",
            "industrial_training_in_academic_schedule": "Yes",
        })
        self.service.import_records(
            college_id=self.college_id, source_file="college.xlsx",
            source_sheet="Students", records=[row],
        )
        status = self.connection.execute(
            "SELECT regular_student, industrial_training, industrial_training_in_academic_schedule FROM students WHERE pin_number='26010-CM-003'"
        ).fetchone()
        self.assertEqual(tuple(status), (0, 1, 1))

    def test_pin_whitespace_is_normalized_before_insert(self):
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Sheet1",
            records=[self.record(" 26010 - CM - 001 ", "Student One")],
        )
        self.assertEqual(result["inserted"], 1)
        row = self.connection.execute(
            "SELECT pin_number FROM students WHERE college_id=?",
            (self.college_id,),
        ).fetchone()
        self.assertEqual(row["pin_number"], "26010-CM-001")

    def test_existing_pin_is_skipped_not_overwritten(self):
        self.connection.execute(
            """INSERT INTO students (college_id, pin_number, participant_name)
               VALUES (?, '26010-CM-001', 'Original Name')""",
            (self.college_id,),
        )
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Sheet1",
            records=[self.record("26010-CM-001", "Changed Name"), self.record("26010-CM-002", "New Student")],
        )
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(len(result["duplicates"]), 1)
        row = self.connection.execute(
            "SELECT participant_name FROM students WHERE pin_number='26010-CM-001'"
        ).fetchone()
        self.assertEqual(row["participant_name"], "Original Name")

    def test_repeated_pin_inside_same_workbook_is_skipped(self):
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Sheet1",
            records=[
                self.record("26010-CM-001", "First Name"),
                self.record(" 26010-CM-001 ", "Second Name"),
            ],
        )
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(len(result["duplicates"]), 1)
        self.assertEqual(result["duplicates"][0]["reason"], "duplicate_in_workbook")
        student = self.connection.execute(
            "SELECT participant_name FROM students WHERE college_id=? AND pin_number=?",
            (self.college_id, "26010-CM-001"),
        ).fetchone()
        self.assertEqual(student["participant_name"], "First Name")

    def test_import_acquires_write_lock_before_duplicate_lookup(self):
        statements = []
        self.connection.set_trace_callback(statements.append)
        self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Sheet1",
            records=[self.record("26010-CM-001", "Student One")],
        )
        self.connection.set_trace_callback(None)
        lock_index = next(
            index for index, sql in enumerate(statements)
            if "UPDATE colleges SET updated_at=updated_at" in sql
        )
        lookup_index = next(
            index for index, sql in enumerate(statements)
            if "SELECT * FROM students WHERE college_id" in sql
        )
        self.assertLess(lock_index, lookup_index)

    def test_invalid_rows_are_counted_but_not_inserted(self):
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Sheet1",
            records=[self.record("26010-CM-001", "Valid Student")],
            invalid_count=2,
        )
        self.assertEqual(result["total_rows"], 3)
        self.assertEqual(result["invalid"], 2)
        self.assertEqual(result["status"], "COMPLETED_WITH_SKIPS")
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM students").fetchone()[0], 1)

    def test_database_error_rolls_back_all_rows_and_batch(self):
        self.connection.execute(
            """CREATE TRIGGER reject_second_student BEFORE INSERT ON students
               WHEN NEW.pin_number='26010-CM-002'
               BEGIN SELECT RAISE(ABORT, 'forced test failure'); END;"""
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.import_records(
                college_id=self.college_id,
                source_file="college.xlsx",
                source_sheet="Sheet1",
                records=[self.record("26010-CM-001", "Student One"), self.record("26010-CM-002", "Student Two")],
            )
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM students").fetchone()[0], 0)
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0], 0)

    def test_singles_and_doubles_imports_match_distinct_official_events(self):
        singles = self.record("26010-CM-011", "Singles Player")
        singles["event_name"] = "Table Tennis Singles"
        doubles = self.record("26010-CM-012", "Doubles Player")
        doubles["event_name"] = "Table Tennis (Doubles)"
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Participants",
            records=[singles, doubles],
        )
        self.assertEqual(result["event_preferences"], {"matched": 2, "unmatched": 0})
        rows = self.connection.execute(
            """SELECT s.pin_number, e.event_code, p.match_status
               FROM participant_event_preferences p
               JOIN students s ON s.id=p.student_id
               JOIN events e ON e.id=p.event_id
               ORDER BY s.pin_number"""
        ).fetchall()
        self.assertEqual(
            [(row["pin_number"], row["event_code"], row["match_status"]) for row in rows],
            [
                ("26010-CM-011", "game-b-table-tennis-singles", "MATCHED"),
                ("26010-CM-012", "game-b-table-tennis-doubles", "MATCHED"),
            ],
        )

    def test_generic_racket_sport_import_remains_unmatched(self):
        record = self.record("26010-CM-013", "Unspecified Player")
        record["event_name"] = "Table Tennis"
        result = self.service.import_records(
            college_id=self.college_id,
            source_file="college.xlsx",
            source_sheet="Participants",
            records=[record],
        )
        self.assertEqual(result["event_preferences"], {"matched": 0, "unmatched": 1})
        preference = self.connection.execute(
            """SELECT event_id, match_status FROM participant_event_preferences
               WHERE source_event_name='Table Tennis'"""
        ).fetchone()
        self.assertIsNone(preference["event_id"])
        self.assertEqual(preference["match_status"], "UNMATCHED")

    def test_inactive_or_unknown_college_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "active college"):
            self.service.import_records(
                college_id=999,
                source_file="college.xlsx",
                source_sheet="Sheet1",
                records=[self.record("26010-CM-001", "Student One")],
            )


if __name__ == "__main__":
    unittest.main()
