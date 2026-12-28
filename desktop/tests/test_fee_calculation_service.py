import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.fee_calculation_service import FeeCalculationService
from ipsgm.services.staff_service import StaffService
from ipsgm.services.room_allocation_service import RoomAllocationService


class FeeCalculationServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.context = get_connection(Path(self.temp_dir.name) / "fees.sqlite3")
        self.connection = self.context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.college_id = self.connection.execute(
            """INSERT INTO colleges (college_code, name, student_strength)
               VALUES ('010', 'Test Polytechnic', 100)"""
        ).lastrowid
        self.level_id = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code='REGIONAL'"
        ).fetchone()["id"]
        self.student_id = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, date_of_birth,
                regular_student, industrial_training, industrial_training_in_academic_schedule)
               VALUES (?, 'PIN-001', 'Student One', 'Male', '2007-05-01', 1, 0, 0)""",
            (self.college_id,),
        ).lastrowid
        self.connection.execute("UPDATE students SET approval_status='APPROVED' WHERE id=?", (self.student_id,))
        self.staff = StaffService(self.connection)
        self.faculty_id = self.staff.create_staff(
            college_id=self.college_id, full_name="Faculty One",
            staff_category="PARTICIPATING_FACULTY", gender="Male",
        )
        self.connection.execute("UPDATE staff_members SET approval_status='APPROVED' WHERE id=?", (self.faculty_id,))
        self.officiating_id = self.staff.create_staff(
            college_id=self.college_id, full_name="Official One",
            staff_category="OFFICIATING", gender="Male",
        )
        self.connection.execute("UPDATE staff_members SET approval_status='APPROVED' WHERE id=?", (self.officiating_id,))
        self.fees = FeeCalculationService(self.connection)

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def test_student_and_staff_fees_are_once_per_person_per_level_regardless_of_event_count(self):
        kabaddi = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        chess = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-chess'"
        ).fetchone()["id"]
        self.connection.execute(
            """INSERT INTO event_assignments
               (student_id,event_id,competition_level_id,chest_number)
               VALUES (?,?,?,'010-kbd-01')""",
            (self.student_id, kabaddi, self.level_id),
        )
        self.connection.execute(
            """INSERT INTO event_assignments
               (student_id,event_id,competition_level_id,chest_number)
               VALUES (?,?,?,'010-chess-01')""",
            (self.student_id, chess, self.level_id),
        )
        for code in ("staff-men-table-tennis-singles", "staff-men-badminton-singles"):
            event_id = self.connection.execute(
                "SELECT id FROM staff_events WHERE event_code=?", (code,)
            ).fetchone()["id"]
            self.staff.assign_event(
                staff_id=self.faculty_id, staff_event_id=event_id,
                competition_level="Regional",
            )
        result = self.fees.calculate_college(
            college_id=self.college_id, competition_level="Regional"
        )
        self.assertEqual(result["participant_count"], 1)
        self.assertEqual(result["faculty_count"], 1)
        self.assertEqual(result["level_dues"], 900.0)
        self.assertEqual(result["institution_contribution"], 5000.0)
        self.assertEqual(result["total_college_dues"], 5900.0)

    def test_pending_students_and_staff_are_excluded_from_fees(self):
        pending_student_id = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, date_of_birth,
                regular_student, industrial_training, industrial_training_in_academic_schedule)
               VALUES (?, 'PIN-PENDING', 'Pending Student', 'Male', '2007-05-01', 1, 0, 0)""",
            (self.college_id,),
        ).lastrowid
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        self.connection.execute(
            """INSERT INTO event_assignments
               (student_id,event_id,competition_level_id,chest_number)
               VALUES (?,?,?,'010-kbd-pending')""",
            (pending_student_id, event_id, self.level_id),
        )

        pending_staff_id = self.staff.create_staff(
            college_id=self.college_id, full_name="Pending Faculty",
            staff_category="PARTICIPATING_FACULTY", gender="Male",
        )
        staff_event_id = self.connection.execute(
            "SELECT id FROM staff_events WHERE event_code='staff-men-table-tennis-singles'"
        ).fetchone()["id"]
        self.staff.assign_event(
            staff_id=pending_staff_id, staff_event_id=staff_event_id,
            competition_level="Regional",
        )

        result = self.fees.calculate_college(
            college_id=self.college_id, competition_level="Regional"
        )
        self.assertEqual(result["participant_count"], 0)
        self.assertEqual(result["faculty_count"], 0)
        self.assertEqual(result["level_dues"], 0.0)

    def test_approved_student_with_matched_imported_event_is_charged_before_assignment(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        self.connection.execute(
            """INSERT INTO import_batches
               (id,college_id,source_file,source_sheet,status,total_rows,inserted_rows)
               VALUES ('fee-event-choice',?,'students.xlsx','Students','COMPLETED',1,1)""",
            (self.college_id,),
        )
        self.connection.execute(
            """INSERT INTO participant_event_preferences
               (student_id,import_batch_id,source_event_name,event_id,match_status)
               VALUES (?,'fee-event-choice','Games: Kabaddi',?,'MATCHED')""",
            (self.student_id, event_id),
        )
        result = self.fees.calculate_college(
            college_id=self.college_id, competition_level="Regional"
        )
        self.assertEqual(result["participant_count"], 1)
        self.assertEqual(result["level_dues"], 400.0)

    def test_approved_student_without_any_event_is_not_charged(self):
        result = self.fees.calculate_college(
            college_id=self.college_id, competition_level="Regional"
        )
        self.assertEqual(result["participant_count"], 0)
        self.assertEqual(result["level_dues"], 0.0)

    def test_minimum_institution_contribution_applies(self):
        self.connection.execute(
            "UPDATE colleges SET student_strength=10 WHERE id=?", (self.college_id,)
        )
        result = self.fees.calculate_college(
            college_id=self.college_id, competition_level="State"
        )
        self.assertEqual(result["institution_contribution"], 750.0)

    def test_room_allocation_is_free_and_officiating_honorarium_is_separate(self):
        rooms = RoomAllocationService(self.connection)
        room_id = rooms.create_room(
            host_college_id=self.college_id, room_number="A-101", student_capacity=10
        )
        rooms.allocate_room(
            room_id=room_id, participant_college_id=self.college_id,
            competition_level="Regional", allocated_students=3, stay_days=3,
        )
        result = self.fees.calculate_college(
            college_id=self.college_id,
            competition_level="Regional",
            officiating_faculty_days={self.officiating_id: 2},
        )
        # Accommodation is free and the legacy bed-day metric is no longer tracked.
        self.assertEqual(result["accommodation_bed_days"], 0)
        self.assertEqual(result["accommodation_charge"], 0)
        self.assertEqual(result["level_dues"], 0.0)
        self.assertEqual(result["host_expense_total"], 1000.0)
        self.assertNotIn(
            "Accommodation",
            " ".join(line["description"] for line in result["lines"]),
        )

    def test_calculation_reads_rates_from_official_fee_rules_table(self):
        self.connection.execute(
            "UPDATE fee_rules SET amount_paise=45000 WHERE charge_code='STUDENT_REGIONAL'"
        )
        self.connection.execute(
            "UPDATE fee_rules SET amount_paise=60000 WHERE charge_code='FACULTY_EVENT'"
        )
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        self.connection.execute(
            """INSERT INTO event_assignments
               (student_id,event_id,competition_level_id,chest_number)
               VALUES (?,?,?,'010-kbd-02')""",
            (self.student_id, event_id, self.level_id),
        )
        staff_event_id = self.connection.execute(
            "SELECT id FROM staff_events WHERE event_code='staff-men-table-tennis-singles'"
        ).fetchone()["id"]
        self.staff.assign_event(
            staff_id=self.faculty_id, staff_event_id=staff_event_id,
            competition_level="Regional",
        )
        result = self.fees.calculate_college(
            college_id=self.college_id, competition_level="Regional"
        )
        self.assertEqual(result["level_dues"], 1050.0)

    def test_officiating_honorarium_requires_active_officiating_staff(self):
        with self.assertRaisesRegex(ValueError, "not an active officiating faculty"):
            self.fees.calculate_college(
                college_id=self.college_id,
                competition_level="Regional",
                officiating_faculty_days={self.faculty_id: 2},
            )
        with self.assertRaisesRegex(ValueError, "not an active officiating faculty"):
            self.fees.calculate_college(
                college_id=self.college_id,
                competition_level="Regional",
                officiating_faculty_days={999999: 1},
            )

    def test_officiating_honorarium_uses_fee_rule_rate(self):
        self.connection.execute(
            """UPDATE fee_rules SET amount_paise=60000
               WHERE charge_code='OFFICIATING_FACULTY_HONORARIUM_DAY'"""
        )
        result = self.fees.calculate_college(
            college_id=self.college_id,
            competition_level="Regional",
            officiating_faculty_days={self.officiating_id: 2},
        )
        self.assertEqual(result["host_expense_total"], 1200.0)
        self.assertEqual(result["total_college_dues"], 5400.0)


if __name__ == "__main__":
    unittest.main()
