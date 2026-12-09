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
            "Badminton Singles, Table Tennis Doubles; Chess|Carrom\\nVolleyball"
        )
        self.assertEqual(labels, [
            "Badminton Singles", "Table Tennis Doubles", "Chess", "Carrom", "Volleyball"
        ])

    def test_approved_staff_can_be_rejected(self):
        staff_id = self.create_staff("Already Approved")
        self.service.approve_staff(staff_id)
        self.assertTrue(self.service.reject_staff(staff_id))
        status = self.connection.execute(
            "SELECT approval_status FROM staff_members WHERE id=?", (staff_id,)
        ).fetchone()["approval_status"]
        self.assertEqual(status, "REJECTED")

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
