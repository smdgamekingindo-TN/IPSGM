import sqlite3
import tempfile
import unittest
from pathlib import Path
from datetime import date

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.student_service import StudentService, student_age_check


class StudentAgeTests(unittest.TestCase):
    def test_age_boundary(self):
        today = date(2026, 5, 10)
        self.assertEqual(student_age_check("11/05/2004", today=today), (21, ""))
        age, issue = student_age_check("2004-05-10", today=today)
        self.assertEqual(age, 22)
        self.assertTrue(issue)
        self.assertEqual(student_age_check("29-02-2008", today=today), (18, ""))

    def test_missing_invalid_and_future_dates(self):
        for value in ("", "31/02/2008", "202", "2026-05-11"):
            age, issue = student_age_check(value, today=date(2026, 5, 10))
            self.assertIsNone(age)
            self.assertTrue(issue)


class StudentServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "students.sqlite3"
        self.migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
        self.connection_context = get_connection(self.database_path)
        self.connection = self.connection_context.__enter__()
        run_migrations(self.connection, self.migrations_dir)
        self.connection.execute(
            "INSERT INTO colleges (college_code, name) VALUES ('010', 'Test Polytechnic')"
        )
        self.college_id = self.connection.execute(
            "SELECT id FROM colleges WHERE college_code='010'"
        ).fetchone()["id"]
        self.service = StudentService(self.connection)

    def tearDown(self):
        self.connection_context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def create_student(self, **overrides):
        data = {
            "college_id": self.college_id,
            "pin_number": "26010-CM-001",
            "participant_name": "Student One",
            "gender": "Male",
            "date_of_birth": "2007-05-01",
            "regular_student": True,
        }
        data.update(overrides)
        return self.service.create_student(data)

    def create_event(self, code, name, event_type=None, category="Male"):
        if event_type == "team":
            event_type = None
        return self.connection.execute(
            """INSERT INTO events (event_code, event_name, sport_type, event_type, gender_category)
               VALUES (?, ?, 'athletics', ?, ?)""",
            (code, name, event_type, category),
        ).lastrowid

    def test_create_and_retrieve_student(self):
        student_id = self.create_student()
        row = self.connection.execute(
            "SELECT * FROM students WHERE id=?", (student_id,)
        ).fetchone()
        self.assertEqual(row["pin_number"], "26010-CM-001")
        self.assertEqual(row["participant_name"], "Student One")

    def test_duplicate_pin_within_college_is_rejected(self):
        self.create_student()
        with self.assertRaisesRegex(ValueError, "PIN already exists"):
            self.create_student(participant_name="Second Student")

    def test_update_pin_rejects_blank_and_duplicate(self):
        student_id = self.create_student()
        self.create_student(pin_number="OTHER")
        for pin in ("", "   ", "other"):
            with self.subTest(pin=pin), self.assertRaisesRegex(ValueError, "PIN"):
                self.service.update_student(student_id, {
                    "participant_name": "Student One", "pin_number": pin,
                })
        self.assertEqual(self.service.students.get(student_id)["pin_number"], "26010-CM-001")

    def test_eligibility_check_is_persisted(self):
        student_id = self.create_student()
        result = self.service.evaluate_eligibility(student_id, "Regional")
        self.assertIn(result["status"], {"ELIGIBLE", "NEEDS_REVIEW"})
        self.assertTrue(any("Student status confirmed" in item for item in result["passed"]))
        saved = self.connection.execute(
            "SELECT status, rule_version, details_json FROM eligibility_checks"
        ).fetchone()
        self.assertEqual(saved["status"], result["status"])
        self.assertIn(result["rule_version"], saved["details_json"])

    def test_student_can_be_updated_without_changing_pin_or_college(self):
        student_id = self.create_student()
        self.service.update_student(student_id, {
            "participant_name": "  Updated   Name ",
            "gender": "Female",
            "date_of_birth": "2007-06-01",
            "year_or_branch": "2nd Year CM",
            "mobile": "9876543210",
            "regular_student": True,
            "industrial_training": False,
            "industrial_training_in_academic_schedule": False,
        })
        row = self.connection.execute(
            "SELECT * FROM students WHERE id=?", (student_id,)
        ).fetchone()
        self.assertEqual(row["participant_name"], "Updated Name")
        self.assertEqual(row["gender"], "Female")
        self.assertEqual(row["pin_number"], "26010-CM-001")
        self.assertEqual(row["college_id"], self.college_id)
        self.assertEqual(row["regular_student"], 1)

    def test_contact_edits_normalize_dates_and_preserve_category(self):
        sid = self.create_student()
        data = dict(participant_name="Student", mobile="0123456789", date_of_birth="29/02/2008")
        self.service.update_student(sid, data)
        row = self.service.students.get(sid)
        self.assertEqual((row["date_of_birth"], row["mobile"], row["gender"]),
                         ("2008-02-29", "0123456789", "Male"))
        with self.assertRaisesRegex(ValueError, "Date of birth"):
            self.service.update_student(sid, dict(data, date_of_birth="29/02/2007"))
        self.service.update_student(sid, dict(data, date_of_birth="", mobile=""))
        row = self.service.students.get(sid)
        self.assertIsNone(row["date_of_birth"])
        self.assertIsNone(row["mobile"])

    def add_event_preference(self, student_id, event_id, *, batch_id="ATHLETICS-IMPORT"):
        self.connection.execute(
            """INSERT OR IGNORE INTO import_batches
               (id,college_id,source_file,source_sheet,status,total_rows,inserted_rows)
               VALUES (?,?,'students.xlsx','Students','COMPLETED',1,1)""",
            (batch_id, self.college_id),
        )
        event = self.connection.execute(
            "SELECT event_name FROM events WHERE id=?", (event_id,)
        ).fetchone()
        self.connection.execute(
            """INSERT INTO participant_event_preferences
               (student_id,import_batch_id,source_event_name,event_id,match_status)
               VALUES (?,?,?,?, 'MATCHED')""",
            (student_id, batch_id, event["event_name"], event_id),
        )

    def test_approval_enforces_two_student_college_limit_for_athletics_event(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='ath-b-100m'"
        ).fetchone()["id"]
        # The official event catalogue already seeds this event's capacity.
        students = [
            self.create_student(
                pin_number=f"26010-CM-{index:03d}",
                participant_name=f"Athlete {index}",
            )
            for index in range(1, 4)
        ]
        for student_id in students:
            self.add_event_preference(student_id, event_id)
        self.assertTrue(self.service.approve_student(students[0], "Regional"))
        self.assertTrue(self.service.approve_student(students[1], "Regional"))
        with self.assertRaisesRegex(ValueError, "College event capacity exceeded for 100 Metres:"):
            self.service.approve_student(students[2], "Regional")
        status = self.connection.execute(
            "SELECT approval_status FROM students WHERE id=?", (students[2],)
        ).fetchone()["approval_status"]
        self.assertEqual(status, "PENDING")

    def test_approval_applies_boys_athletics_track_and_field_limits_to_imported_choices(self):
        student_id = self.create_student()
        event_specs = [
            ("ath-b-t1", "Track 1", "track"),
            ("ath-b-t2", "Track 2", "track"),
            ("ath-b-t3", "Track 3", "track"),
            ("ath-b-t4", "Track 4", "track"),
        ]
        for code, name, event_type in event_specs:
            event_id = self.create_event(code, name, event_type, "Male")
            self.add_event_preference(student_id, event_id, batch_id=f"IMPORT-{code}")
        with self.assertRaisesRegex(ValueError, "track events; maximum is 3"):
            self.service.approve_student(student_id, "Regional")

    def test_boys_can_choose_three_track_and_two_field_athletics_events(self):
        student_id = self.create_student()
        specs = [
            ("ath-b-track-a", "Track A", "track"),
            ("ath-b-track-b", "Track B", "track"),
            ("ath-b-field-a", "Field A", "field"),
            ("ath-b-field-b", "Field B", "field"),
        ]
        for code, name, event_type in specs:
            event_id = self.create_event(code, name, event_type, "Male")
            self.add_event_preference(student_id, event_id, batch_id=f"IMPORT-{code}")
        self.assertTrue(self.service.approve_student(student_id, "Regional"))

    def test_boys_three_field_events_are_blocked_even_if_track_limit_passes(self):
        student_id = self.create_student()
        specs = [
            ("ath-b-track-1", "Track 1", "track"),
            ("ath-b-track-2", "Track 2", "track"),
            ("ath-b-track-3", "Track 3", "track"),
            ("ath-b-field-1", "Field 1", "field"),
            ("ath-b-field-2", "Field 2", "field"),
            ("ath-b-field-3", "Field 3", "field"),
        ]
        for code, name, event_type in specs:
            event_id = self.create_event(code, name, event_type, "Male")
            self.add_event_preference(student_id, event_id, batch_id=f"IMPORT-{code}")
        with self.assertRaisesRegex(ValueError, "field events; maximum is 2"):
            self.service.approve_student(student_id, "Regional")

    def test_valid_regular_student_can_be_approved(self):
        student_id = self.create_student()
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        self.add_event_preference(student_id, event_id)
        self.assertTrue(self.service.approve_student(student_id))
        status = self.connection.execute(
            "SELECT approval_status FROM students WHERE id=?", (student_id,)
        ).fetchone()["approval_status"]
        self.assertEqual(status, "APPROVED")

    def test_student_with_unresolved_eligibility_cannot_be_approved(self):
        student_id = self.create_student(
            regular_student=None, industrial_training=None,
            industrial_training_in_academic_schedule=None,
        )
        event_id = self.connection.execute("SELECT id FROM events WHERE event_code='game-b-kabaddi'").fetchone()["id"]
        self.add_event_preference(student_id, event_id)
        with self.assertRaisesRegex(ValueError, "needs review and cannot be approved"):
            self.service.approve_student(student_id)
        status = self.connection.execute(
            "SELECT approval_status FROM students WHERE id=?", (student_id,)
        ).fetchone()["approval_status"]
        self.assertEqual(status, "PENDING")
    def test_student_with_out_of_range_pin_cannot_be_approved(self):
        student_id = self.create_student(pin_number="23010-CM-001")
        event_id = self.connection.execute("SELECT id FROM events WHERE event_code='game-b-kabaddi'").fetchone()["id"]
        self.add_event_preference(student_id, event_id)
        with self.assertRaisesRegex(ValueError, "ineligible and cannot be approved"):
            self.service.approve_student(student_id)
        status = self.connection.execute(
            "SELECT approval_status FROM students WHERE id=?", (student_id,)
        ).fetchone()["approval_status"]
        self.assertEqual(status, "PENDING")

    def test_approved_student_can_be_rejected(self):
        student_id = self.create_student()
        self.connection.execute(
            "UPDATE students SET approval_status='APPROVED' WHERE id=?", (student_id,)
        )
        self.service.reject_student(student_id)
        status = self.connection.execute(
            "SELECT approval_status FROM students WHERE id=?", (student_id,)
        ).fetchone()["approval_status"]
        self.assertEqual(status, "REJECTED")

    def test_student_can_be_marked_not_approved(self):
        student_id = self.create_student()
        self.assertTrue(self.service.reject_student(student_id))
        row = self.connection.execute(
            "SELECT approval_status FROM students WHERE id=?", (student_id,)
        ).fetchone()
        self.assertEqual(row["approval_status"], "REJECTED")

    def test_student_can_be_permanently_deleted_with_eligibility_history(self):
        student_id = self.create_student()
        self.service.evaluate_eligibility(student_id, "Regional")
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM eligibility_checks WHERE student_id=?",
                (student_id,),
            ).fetchone()[0],
            1,
        )
        self.assertTrue(self.service.delete_student(student_id))
        self.assertIsNone(
            self.connection.execute(
                "SELECT id FROM students WHERE id=?", (student_id,)
            ).fetchone()
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM eligibility_checks WHERE student_id=?",
                (student_id,),
            ).fetchone()[0],
            0,
        )
        with self.assertRaisesRegex(ValueError, "not found"):
            self.service.delete_student(student_id)

    def test_gender_alias_is_normalized(self):
        student_id = self.create_student(gender="m")
        row = self.connection.execute(
            "SELECT gender FROM students WHERE id=?", (student_id,)
        ).fetchone()
        self.assertEqual(row["gender"], "Male")



    def test_student_without_event_cannot_be_approved(self):
        from ipsgm.services.student_service import StudentService, student_age_check

        student_id = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender,
                regular_student, industrial_training, industrial_training_in_academic_schedule)
               VALUES (?, 'NO-EVENT-001', 'No Event Student', 'Male', 1, 0, 0)""",
            (self.college_id,),
        ).lastrowid
        with self.assertRaisesRegex(ValueError, "valid event must be selected"):
            StudentService(self.connection).approve_student(student_id, "Regional")

if __name__ == "__main__":
    unittest.main()
