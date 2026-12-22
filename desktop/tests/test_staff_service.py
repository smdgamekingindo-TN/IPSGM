import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.staff_service import StaffService


class StaffServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "staff.sqlite3"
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
        self.service = StaffService(self.connection)

    def tearDown(self):
        self.connection_context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def create_staff(self, name):
        return self.service.create_staff(
            college_id=self.college_id,
            full_name=name,
            staff_category="PARTICIPATING_FACULTY",
            gender="Male",
        )

    def test_simplified_registration_preserves_existing_officials(self):
        new_id = self.service.create_staff(college_id=self.college_id, full_name="New faculty")
        official = self.service.create_staff(
            college_id=self.college_id, full_name="Official", staff_category="OFFICIATING", mobile="1234567890"
        )
        self.service.update_staff(official, college_id=self.college_id, full_name="Updated")
        rows = {row["id"]: row for row in self.service.list_staff()}
        self.assertEqual(rows[new_id]["staff_category"], "PARTICIPATING_FACULTY")
        self.assertIsNone(rows[new_id]["mobile"])
        self.assertEqual(rows[official]["staff_category"], "OFFICIATING")
        self.assertEqual(rows[official]["mobile"], "1234567890")
        self.assertFalse(self.service.list_staff(search="1234567890"))

    def test_edit_preserves_legacy_designation_when_omitted(self):
        fields = dict(college_id=self.college_id, staff_category="PARTICIPATING_FACULTY")
        staff_id = self.service.create_staff(**fields, full_name="Original", designation="Lecturer")
        self.service.update_staff(staff_id, **fields, full_name="Updated", mobile="9876543210")
        row = self.connection.execute(
            "SELECT full_name, designation, mobile FROM staff_members WHERE id=?", (staff_id,)
        ).fetchone()
        self.assertEqual(tuple(row), ("Updated", "Lecturer", "9876543210"))

    def test_staff_can_be_approved_or_marked_not_approved(self):
        approved_id = self.create_staff("Approved Staff")
        rejected_id = self.create_staff("Rejected Staff")

        self.assertTrue(self.service.approve_staff(approved_id))
        self.assertTrue(self.service.reject_staff(rejected_id))

        statuses = {
            row["id"]: row["approval_status"]
            for row in self.connection.execute(
                "SELECT id, approval_status FROM staff_members"
            ).fetchall()
        }
        self.assertEqual(statuses[approved_id], "APPROVED")
        self.assertEqual(statuses[rejected_id], "REJECTED")

    def test_staff_game_labels_split_only_on_delimiters(self):
        labels = self.service.split_staff_game_labels(
            "Badminton Singles, Table Tennis Doubles; Chess|Carrom\nVolleyball"
        )
        self.assertEqual(labels, [
            "Badminton Singles", "Table Tennis Doubles", "Chess", "Carrom", "Volleyball"
        ])

    def test_workbook_game_labels_resolve_racket_singles_and_cricket(self):
        for label in ("Table Tennis", "Badminton"):
            matches = self.service.find_staff_events(label, "Male")
            self.assertEqual(len(matches), 1, label)
            self.assertEqual(matches[0]["event_name"], label + " Singles")
        cricket = self.service.find_staff_events("Cricket", "Male")
        self.assertEqual(len(cricket), 1)
        self.assertEqual(cricket[0]["event_name"], "Cricket")

    def test_staff_catalogue_repairs_missing_cricket_event(self):
        cricket_id = self.connection.execute(
            "SELECT id FROM staff_events WHERE event_code='staff-men-cricket'"
        ).fetchone()["id"]
        self.connection.execute(
            "DELETE FROM staff_event_participation_limits WHERE staff_event_id=?",
            (cricket_id,),
        )
        self.connection.execute("DELETE FROM staff_events WHERE id=?", (cricket_id,))

        repaired = StaffService(self.connection)
        cricket = repaired.find_staff_events("Cricket", "Male")
        self.assertEqual(len(cricket), 1)
        limit = self.connection.execute(
            """SELECT max_on_field, max_substitutes
               FROM staff_event_participation_limits WHERE staff_event_id=?""",
            (cricket[0]["id"],),
        ).fetchone()
        self.assertEqual(tuple(limit), (11, 4))

    def test_staff_event_settings_switch_between_individual_and_team(self):
        singles = self.service.find_staff_event("Badminton Singles", "Male")
        doubles = self.service.find_staff_event("Badminton Doubles", "Male")

        self.service.update_staff_event_settings(
            staff_event_id=int(singles["id"]), event_format="INDIVIDUAL", max_on_field=3, max_substitutes=0
        )
        self.service.update_staff_event_settings(
            staff_event_id=int(doubles["id"]), event_format="TEAM", max_on_field=2, max_substitutes=1
        )

        settings = {
            int(row["id"]): (row["event_format"], int(row["max_on_field"]), int(row["max_substitutes"]))
            for row in self.service.list_staff_event_settings()
        }
        self.assertEqual(settings[int(singles["id"])], ("INDIVIDUAL", 3, 0))
        self.assertEqual(settings[int(doubles["id"])], ("TEAM", 2, 1))

        with self.assertRaisesRegex(ValueError, "at least"):
            self.service.update_staff_event_settings(
                staff_event_id=int(doubles["id"]), event_format="TEAM",
                max_on_field=1, max_substitutes=0
            )

    def test_approved_staff_can_be_rejected(self):
        staff_id = self.create_staff("Already Approved")
        self.service.approve_staff(staff_id)
        self.assertTrue(self.service.reject_staff(staff_id))
        status = self.connection.execute(
            "SELECT approval_status FROM staff_members WHERE id=?", (staff_id,)
        ).fetchone()["approval_status"]
        self.assertEqual(status, "REJECTED")

    def test_staff_chest_number_requires_approval_and_full_faculty_event_fee(self):
        staff_id = self.create_staff("Chest Number Staff")
        event = self.service.find_staff_event("Badminton Singles", "Male")
        assignment_id = self.service.assign_event(
            staff_id=staff_id, staff_event_id=int(event["id"]),
            competition_level="REGIONAL",
        )
        with self.assertRaisesRegex(ValueError, "approval is required"):
            self.service.issue_chest_number(assignment_id)
        self.service.approve_staff(staff_id)
        with self.assertRaisesRegex(ValueError, "Full participating-faculty fee"):
            self.service.issue_chest_number(assignment_id)
        self.connection.execute(
            """INSERT INTO payment_records
               (receipt_number,college_id,charge_code,level_code,amount_paise,
                paid_on,payment_method,notes)
               VALUES ('STAFF-FEE-TEST',?,'FACULTY_EVENT','REGIONAL',50000,
                       '2026-12-10','UPI',?)""",
            (self.college_id, f"PERSON_PAYMENT|STAFF|{staff_id}|REGIONAL"),
        )
        self.connection.execute("UPDATE payment_records SET is_voided=1 WHERE receipt_number='STAFF-FEE-TEST'")
        with self.assertRaisesRegex(ValueError, "Full participating-faculty fee"):
            self.service.issue_chest_number(assignment_id)
        self.connection.execute("UPDATE payment_records SET is_voided=0 WHERE receipt_number='STAFF-FEE-TEST'")
        result = self.service.issue_chest_number(assignment_id)
        self.assertRegex(result["chest_number"], r"^010-BDS-(0[1-9]|1[0-9]|2[0-9])$")
        again = self.service.issue_chest_number(assignment_id)
        self.assertEqual(again["chest_number"], result["chest_number"])

    def test_staff_chest_numbers_are_unique_per_college_event_and_level(self):
        event = self.service.find_staff_event("Badminton Singles", "Male")
        staff_ids = [self.create_staff("Staff Chest One"), self.create_staff("Staff Chest Two")]
        assignment_ids = []
        for staff_id in staff_ids:
            self.service.approve_staff(staff_id)
            assignment_ids.append(self.service.assign_event(
                staff_id=staff_id, staff_event_id=int(event["id"]),
                competition_level="REGIONAL",
            ))
        self.connection.execute(
            """INSERT INTO payment_records
               (receipt_number,college_id,charge_code,level_code,amount_paise,
                paid_on,payment_method,notes)
               VALUES ('STAFF-FEE-TEST-2',?,'FACULTY_EVENT','REGIONAL',100000,
                       '2026-12-10','UPI',?)""",
            (self.college_id, f"PERSON_PAYMENT|STAFF|{staff_ids[0]}|REGIONAL"),
        )
        self.connection.execute(
            """INSERT INTO payment_records
               (receipt_number,college_id,charge_code,level_code,amount_paise,
                paid_on,payment_method,notes)
               VALUES ('STAFF-FEE-TEST-3',?,'FACULTY_EVENT','REGIONAL',50000,
                       '2026-12-10','UPI',?)""",
            (self.college_id, f"PERSON_PAYMENT|STAFF|{staff_ids[1]}|REGIONAL"),
        )
        numbers = [self.service.issue_chest_number(item)["chest_number"] for item in assignment_ids]
        self.assertEqual(len(set(numbers)), 2)
        self.assertTrue(all(number.startswith("010-BDS-") for number in numbers))

    def test_delete_staff_removes_only_selected_record(self):
        selected_id = self.create_staff("Selected Staff")
        retained_id = self.create_staff("Retained Staff")

        self.assertTrue(self.service.delete_staff(selected_id))

        self.assertIsNone(
            self.connection.execute(
                "SELECT id FROM staff_members WHERE id=?", (selected_id,)
            ).fetchone()
        )
        self.assertIsNotNone(
            self.connection.execute(
                "SELECT id FROM staff_members WHERE id=?", (retained_id,)
            ).fetchone()
        )
        with self.assertRaisesRegex(ValueError, "not found"):
            self.service.delete_staff(selected_id)


if __name__ == "__main__":
    unittest.main()
