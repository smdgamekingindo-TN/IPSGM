import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.event_service import EventService
from ipsgm.services.participant_assignment_service import ParticipantAssignmentService


class ParticipantAssignmentServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.connection_context = get_connection(Path(self.temp_dir.name) / "assignments.sqlite3")
        self.connection = self.connection_context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.connection.execute(
            "INSERT INTO colleges (college_code, name) VALUES ('010', 'Test Polytechnic')"
        )
        self.college_id = self.connection.execute(
            "SELECT id FROM colleges WHERE college_code='010'"
        ).fetchone()["id"]
        self.student_id = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, date_of_birth,
                regular_student, industrial_training, industrial_training_in_academic_schedule)
               VALUES (?, '26010-CM-001', 'Student One', 'Male', '2007-05-01', 1, 0, 0)""",
            (self.college_id,),
        ).lastrowid
        self.connection.execute("UPDATE students SET approval_status='APPROVED' WHERE id=?", (self.student_id,))
        self._record_student_payment(self.student_id)
        self._record_student_payment(self.student_id, "STATE")

        self.events = EventService(self.connection)
        self.assignments = ParticipantAssignmentService(self.connection)

    def _record_student_payment(self, student_id, level="REGIONAL"):
        amount = 60000 if level == "STATE" else 40000
        self.connection.execute(
            """INSERT INTO payment_records
               (receipt_number, college_id, charge_code, level_code, amount_paise,
                paid_on, payment_method, notes)
               VALUES (?, ?, ?, ?, ?, '2026-12-09', 'UPI', ?)""",
            (f"TEST-STUDENT-{student_id}-{level}", self.college_id,
             f"STUDENT_{level}", level, amount,
             f"PERSON_PAYMENT|STUDENT|{student_id}|{level}"),
        )

    def tearDown(self):
        self.connection_context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def create_event(self, code, name, event_type="track", category="Male", sport_type="Athletics"):
        return self.events.create_event({
            "event_code": code, "event_name": name, "sport_type": sport_type,
            "event_type": event_type, "gender_category": category,
        })

    def test_event_assignment_does_not_generate_event_scoped_chest_number(self):
        event_id = self.create_event("KBD", "Kabaddi", event_type=None, sport_type="Games")
        outcome = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        self.assertIsNone(outcome["chest_number"])
        self.assertEqual(self.connection.execute(
            "SELECT COUNT(*) FROM event_chest_numbers WHERE assignment_id=?",
            (outcome["assignment_id"],),
        ).fetchone()[0], 0)

    def test_chest_numbers_are_random_unique_and_global_per_student(self):
        first = self.create_event("100M", "100 Metres")
        second = self.create_event("200M", "200 Metres")
        second_student = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, date_of_birth,
                regular_student, industrial_training, industrial_training_in_academic_schedule,
                approval_status)
               VALUES (?, '26010-CM-002', 'Student Two', 'Male', '2007-05-01', 1, 0, 0, 'APPROVED')""",
            (self.college_id,),
        ).lastrowid
        self._record_student_payment(second_student)
        first_assignment = self.assignments.assign(
            student_id=self.student_id, event_id=first, competition_level="Regional"
        )
        same_student_other_event = self.assignments.assign(
            student_id=self.student_id, event_id=second, competition_level="Regional"
        )
        self.assignments.assign(
            student_id=second_student, event_id=first, competition_level="Regional"
        )
        self.assertIsNone(first_assignment["chest_number"])
        self.assertIsNone(same_student_other_event["chest_number"])
        outcomes = self.assignments.allocate_chest_numbers([self.student_id, second_student])
        numbers = [item["chest_number"] for item in outcomes]
        self.assertEqual(len(set(numbers)), 2)
        self.assertTrue(all(isinstance(number, int) and number > 0 for number in numbers))
        first_numbers = {item["student_id"]: item["chest_number"] for item in outcomes}
        again = self.assignments.allocate_chest_numbers([self.student_id, second_student])
        self.assertEqual(
            {item["student_id"]: item["chest_number"] for item in again},
            first_numbers,
        )
        self.assertEqual(
            self.assignments.list_assignments(event_id=first)[0]["chest_number"],
            numbers[0],
        )
        self.assertEqual(
            self.assignments.list_assignments(event_id=second)[0]["chest_number"],
            numbers[0],
        )

    def test_voided_payments_cannot_qualify_for_assignment_or_allocation(self):
        event = self.create_event("TEST100", "Test sprint")
        self.assignments.assign(student_id=self.student_id, event_id=event, competition_level="Regional")
        self.connection.execute("UPDATE payment_records SET is_voided=1")
        with self.assertRaisesRegex(ValueError, "fully paid"):
            self.assignments.allocate_chest_numbers([self.student_id])
        second = self.create_event("TEST200", "Second sprint")
        with self.assertRaisesRegex(ValueError, "Full student participation fee"):
            self.assignments.assign(student_id=self.student_id, event_id=second, competition_level="Regional")

    def test_numbers_held_by_inactive_students_are_reserved(self):
        self.connection.execute(
            """INSERT INTO students (college_id,pin_number,participant_name,is_active,chest_number)
               VALUES (?, 'OLD', 'Withdrawn', 0, 1)""", (self.college_id,))
        event = self.create_event("TEST100", "Test sprint")
        self.assignments.assign(student_id=self.student_id, event_id=event, competition_level="Regional")
        result = self.assignments.allocate_chest_numbers([self.student_id])
        self.assertEqual(result[0]["chest_number"], 2)

    def test_global_chest_number_allocation_accepts_matched_imported_athletics_preference(self):
        event_id = self.create_event("800M", "800 Metres")
        batch_id = "test-athletics-preference-batch"
        self.connection.execute(
            """INSERT INTO import_batches
               (id, college_id, source_file, source_sheet, status, total_rows, inserted_rows)
               VALUES (?, ?, 'students.xlsx', 'Students', 'COMPLETED', 1, 1)""",
            (batch_id, self.college_id),
        )
        self.connection.execute(
            """INSERT INTO participant_event_preferences
               (student_id, import_batch_id, source_event_name, event_id, match_status)
               VALUES (?, ?, 'Sports: 800 Metres', ?, 'MATCHED')""",
            (self.student_id, batch_id, event_id),
        )
        result = self.assignments.allocate_chest_numbers([self.student_id])
        self.assertEqual(result[0]["student_id"], self.student_id)
        self.assertGreater(result[0]["chest_number"], 0)

    def test_global_chest_number_allocation_rejects_pending_student(self):
        event_id = self.create_event("800M-PENDING", "800 Metres Pending")
        batch_id = "test-pending-athletics-preference-batch"
        pending_student = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, date_of_birth,
                regular_student, industrial_training, industrial_training_in_academic_schedule,
                approval_status)
               VALUES (?, '26010-CM-099', 'Pending Student', 'Male', '2007-05-01', 1, 0, 0, 'PENDING')""",
            (self.college_id,),
        ).lastrowid
        self.connection.execute(
            """INSERT INTO import_batches
               (id, college_id, source_file, source_sheet, status, total_rows, inserted_rows)
               VALUES (?, ?, 'students.xlsx', 'Students', 'COMPLETED', 1, 1)""",
            (batch_id, self.college_id),
        )
        self.connection.execute(
            """INSERT INTO participant_event_preferences
               (student_id, import_batch_id, source_event_name, event_id, match_status)
               VALUES (?, ?, 'Sports: 800 Metres', ?, 'MATCHED')""",
            (pending_student, batch_id, event_id),
        )
        with self.assertRaisesRegex(ValueError, "must be approved"):
            self.assignments.allocate_chest_numbers([pending_student])
        self.assignments.assign(student_id=self.student_id, event_id=event_id, competition_level="Regional")
        results = self.assignments.allocate_chest_numbers([pending_student, self.student_id])
        self.assertEqual([r["student_id"] for r in results], [self.student_id])
        self.assertGreater(results[0]["chest_number"], 0)
        self.assertEqual(self.assignments.allocate_chest_numbers([self.student_id, pending_student]), results)
        self.assertIsNone(self.connection.execute(
            "SELECT chest_number FROM students WHERE id=?", (pending_student,)
        ).fetchone()["chest_number"])

    def test_global_chest_number_allocation_rejects_duplicate_numbers(self):
        event_id = self.create_event("100M", "100 Metres")
        self.assignments.assign(student_id=self.student_id, event_id=event_id, competition_level="Regional")
        self.assignments.allocate_chest_numbers([self.student_id])
        second_student = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, date_of_birth,
                regular_student, industrial_training, industrial_training_in_academic_schedule)
               VALUES (?, '26010-CM-002', 'Student Two', 'Male', '2007-05-01', 1, 0, 0)""",
            (self.college_id,),
        ).lastrowid
        with self.assertRaisesRegex(Exception, "UNIQUE constraint failed"):
            self.connection.execute(
                "UPDATE students SET chest_number=(SELECT chest_number FROM students WHERE id=?) WHERE id=?",
                (self.student_id, second_student),
            )

    def test_chest_number_is_blocked_until_full_student_payment_is_recorded(self):
        event_id = self.create_event("KBD", "Kabaddi", event_type=None, sport_type="Games")
        self.connection.execute(
            "DELETE FROM payment_records WHERE notes=?",
            (f"PERSON_PAYMENT|STUDENT|{self.student_id}|REGIONAL",),
        )
        with self.assertRaisesRegex(ValueError, "Full student participation fee"):
            self.assignments.assign(
                student_id=self.student_id, event_id=event_id, competition_level="Regional"
            )

    def test_gender_mismatch_is_blocked(self):
        event_id = self.create_event("100F", "100 Metres Women", category="Female")
        with self.assertRaisesRegex(ValueError, "gender does not match"):
            self.assignments.assign(
                student_id=self.student_id, event_id=event_id, competition_level="Regional"
            )

    def test_boys_three_track_two_field_entries_are_allowed_but_fourth_track_is_blocked(self):
        for index in range(3):
            event_id = self.create_event(f"T{index}", f"Track {index}")
            self.assignments.assign(
                student_id=self.student_id, event_id=event_id, competition_level="Regional"
            )
        for index in range(2):
            event_id = self.create_event(f"F{index}", f"Field {index}", event_type="field")
            self.assignments.assign(
                student_id=self.student_id, event_id=event_id, competition_level="Regional"
            )
        fourth_track = self.create_event("T4", "Track 4")
        with self.assertRaisesRegex(ValueError, "maximum is 3"):
            self.assignments.assign(
                student_id=self.student_id, event_id=fourth_track, competition_level="Regional"
            )

    def test_duplicate_assignment_is_rejected(self):
        event_id = self.create_event("100M", "100 Metres")
        self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        with self.assertRaisesRegex(ValueError, "already assigned"):
            self.assignments.assign(
                student_id=self.student_id, event_id=event_id, competition_level="Regional"
            )


    def test_official_event_catalogue_short_code_is_used_for_chest_number(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        outcome = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        self.assertIsNone(outcome["chest_number"])

    def test_college_event_capacity_includes_substitutes(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-chess'"
        ).fetchone()["id"]
        self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        second_student = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, date_of_birth,
                regular_student, industrial_training, industrial_training_in_academic_schedule, approval_status)
               VALUES (?, '26010-CM-002', 'Student Two', 'Male', '2007-05-01', 1, 0, 0, 'APPROVED')""",
            (self.college_id,),
        ).lastrowid
        self._record_student_payment(second_student)
        with self.assertRaisesRegex(ValueError, "College event limit reached"):
            self.assignments.assign(
                student_id=second_student, event_id=event_id, competition_level="Regional"
            )


    def test_inactive_student_assignment_does_not_consume_event_capacity(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-chess'"
        ).fetchone()["id"]
        self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        self.connection.execute(
            "UPDATE students SET is_active=0 WHERE id=?", (self.student_id,)
        )
        replacement_id = self.connection.execute(
            """INSERT INTO students
               (college_id, pin_number, participant_name, gender, date_of_birth,
                regular_student, industrial_training, industrial_training_in_academic_schedule, approval_status)
               VALUES (?, '26010-CM-003', 'Replacement Student', 'Male', '2007-05-01', 1, 0, 0, 'APPROVED')""",
            (self.college_id,),
        ).lastrowid
        self._record_student_payment(replacement_id)
        outcome = self.assignments.assign(
            student_id=replacement_id, event_id=event_id, competition_level="Regional"
        )
        self.assertIsNone(outcome["chest_number"])

    def test_state_athletics_requires_same_student_to_place_first_or_second_regionally(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='ath-b-100m'"
        ).fetchone()["id"]
        regional = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        from ipsgm.services.event_points_service import EventPointsService
        EventPointsService(self.connection).record_result(
            assignment_id=regional["assignment_id"], place=2
        )
        state = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="State"
        )
        self.assertIsNone(state["chest_number"])

    def test_state_relay_second_place_also_qualifies_for_state(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='ath-b-100x4'"
        ).fetchone()["id"]
        regional = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        from ipsgm.services.event_points_service import EventPointsService
        EventPointsService(self.connection).record_result(
            assignment_id=regional["assignment_id"], place=2
        )
        state = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="State"
        )
        self.assertIsNone(state["chest_number"])

    def test_state_relay_first_place_qualifies_for_state(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='ath-b-100x4'"
        ).fetchone()["id"]
        regional = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        from ipsgm.services.event_points_service import EventPointsService
        EventPointsService(self.connection).record_result(
            assignment_id=regional["assignment_id"], place=1
        )
        state = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="State"
        )
        self.assertIsNone(state["chest_number"])

    def test_numeric_score_does_not_fake_a_regional_placing_for_state_qualification(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        regional = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        from ipsgm.services.event_points_service import EventPointsService
        EventPointsService(self.connection).record_score(
            assignment_id=regional["assignment_id"], points=100
        )
        with self.assertRaisesRegex(ValueError, "requires this same participant"):
            self.assignments.assign(
                student_id=self.student_id, event_id=event_id, competition_level="State"
            )

    def test_state_games_requires_regional_first_place(self):
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        regional = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        from ipsgm.services.event_points_service import EventPointsService
        EventPointsService(self.connection).record_result(
            assignment_id=regional["assignment_id"], place=2
        )
        with self.assertRaisesRegex(ValueError, "1st place in Games"):
            self.assignments.assign(
                student_id=self.student_id, event_id=event_id, competition_level="State"
            )

    def test_assignment_list_filters_by_level_and_unassigns(self):
        event_id = self.create_event("100M", "100 Metres")
        outcome = self.assignments.assign(
            student_id=self.student_id, event_id=event_id, competition_level="Regional"
        )
        rows = self.assignments.list_assignments(
            college_id=self.college_id, event_id=event_id, competition_level="Regional"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["chest_number"], outcome["chest_number"])
        self.assignments.unassign(outcome["assignment_id"])
        self.assertEqual(self.assignments.list_assignments(), [])


if __name__ == "__main__":
    unittest.main()
