import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.college_service import CollegeService
from ipsgm.services.student_service import StudentService


class CollegeDeleteServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.context = get_connection(Path(self.temp_dir.name) / "college-delete.sqlite3")
        self.connection = self.context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.college_id = self.connection.execute(
            "INSERT INTO colleges (college_code, name) VALUES ('010', 'Delete Me Polytechnic')"
        ).lastrowid
        self.other_college_id = self.connection.execute(
            "INSERT INTO colleges (college_code, name) VALUES ('020', 'Keep Me Polytechnic')"
        ).lastrowid

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def test_delete_college_removes_linked_students_and_preserves_other_colleges(self):
        StudentService(self.connection).create_student({
            "college_id": self.college_id,
            "pin_number": "26010-CM-001",
            "participant_name": "Linked Student",
            "gender": "Male",
            "regular_student": True,
        })
        StudentService(self.connection).create_student({
            "college_id": self.other_college_id,
            "pin_number": "26020-CM-001",
            "participant_name": "Unrelated Student",
            "gender": "Male",
            "regular_student": True,
        })

        with patch("ipsgm.services.college_service.get_connection", return_value=self.connection):
            CollegeService().delete_college(self.college_id)

        self.assertIsNone(self.connection.execute(
            "SELECT id FROM colleges WHERE id=?", (self.college_id,)
        ).fetchone())
        self.assertIsNotNone(self.connection.execute(
            "SELECT id FROM colleges WHERE id=?", (self.other_college_id,)
        ).fetchone())
        self.assertEqual(self.connection.execute(
            "SELECT COUNT(*) FROM students WHERE college_id=?", (self.college_id,)
        ).fetchone()[0], 0)
        self.assertEqual(self.connection.execute(
            "SELECT COUNT(*) FROM students WHERE college_id=?", (self.other_college_id,)
        ).fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
