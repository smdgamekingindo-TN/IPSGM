import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.repositories.college_repository import CollegeRepository
from ipsgm.services.college_service import CollegeService
from ipsgm.ui.import_center import ImportCenterWindow
from ipsgm.ui.import_center import ImportCenterWindow


SAMPLE = {
    "college_code": "010",
    "name": "Government Polytechnic, Example",
    "district": "Kakinada",
    "address": "Main Road",
    "contact_person": "Coordinator",
    "contact_phone": "9876543210",
    "contact_email": "college@example.edu",
}


class CollegeValidationTests(unittest.TestCase):
    def test_required_fields(self):
        with self.assertRaisesRegex(ValueError, "College code is required"):
            CollegeService._normalize({**SAMPLE, "college_code": " "})
        with self.assertRaisesRegex(ValueError, "College name is required"):
            CollegeService._normalize({**SAMPLE, "name": ""})

    def test_code_normalized_to_uppercase(self):
        result = CollegeService._normalize({**SAMPLE, "college_code": "abc"})
        self.assertEqual(result["college_code"], "ABC")

    def test_invalid_email_rejected(self):
        with self.assertRaisesRegex(ValueError, "valid contact email"):
            CollegeService._normalize({**SAMPLE, "contact_email": "not-an-email"})


    def test_college_import_preserves_coordinator_and_contact_phone(self):
        class FakeCollegeService:
            def __init__(self):
                self.created = []

            def list_colleges(self, _search):
                return []

            def create_college(self, data):
                self.created.append(data)

        service = FakeCollegeService()
        records = [{
            "college_code": "010",
            "name": "Example Polytechnic",
            "district": "Kakinada",
            "student_strength": 1200,
            "coordinator": "A. Coordinator",
            "coordinator phone": "9876543210",
        }]
        with patch("ipsgm.ui.import_center.CollegeService", return_value=service):
            result = ImportCenterWindow._import_colleges(None, records)

        self.assertEqual(result, {"imported": 1, "skipped": 0})
        self.assertEqual(service.created[0]["contact_person"], "A. Coordinator")
        self.assertEqual(service.created[0]["contact_phone"], "9876543210")


class CollegeRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.sqlite3"
        self.migrations = Path(__file__).resolve().parents[1] / "migrations"
        with get_connection(self.db_path) as connection:
            run_migrations(connection, self.migrations)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_bulk_import_rolls_back_bad_rows_and_skips_duplicates(self):
        with patch("ipsgm.services.college_service.get_connection", lambda: get_connection(self.db_path)):
            service = CollegeService()
            with self.assertRaisesRegex(ValueError, "Row 6"):
                service.import_colleges([SAMPLE, {"college_code": "X"}], first_row=5)
            self.assertEqual(service.list_colleges(), [])
            self.assertEqual(service.import_colleges([SAMPLE, SAMPLE]), {"imported": 1, "skipped": 1})
            self.assertEqual(service.list_colleges()[0]["contact_phone"], SAMPLE["contact_phone"])

    def test_create_search_update_and_deactivate(self):
        with get_connection(self.db_path) as connection:
            repository = CollegeRepository(connection)
            college_id = repository.create(CollegeService._normalize(SAMPLE))
            self.assertEqual(repository.get(college_id)["college_code"], "010")
            self.assertEqual(len(repository.list("Kakinada")), 1)

            changed = {**SAMPLE, "name": "Updated Polytechnic"}
            self.assertTrue(repository.update(college_id, CollegeService._normalize(changed)))
            self.assertEqual(repository.get(college_id)["name"], "Updated Polytechnic")

            self.assertTrue(repository.deactivate(college_id))
            self.assertEqual(repository.list(), [])
            self.assertEqual(len(repository.list(include_inactive=True)), 1)
            self.assertFalse(repository.deactivate(college_id))

    def test_duplicate_college_code_is_rejected_by_database(self):
        with get_connection(self.db_path) as connection:
            repository = CollegeRepository(connection)
            repository.create(CollegeService._normalize(SAMPLE))
            with self.assertRaises(Exception):
                repository.create(CollegeService._normalize({**SAMPLE, "name": "Another College"}))


    def test_student_staff_import_reference_creates_missing_college_from_code_and_name(self):
        with get_connection(self.db_path) as connection:
            college = ImportCenterWindow._college_reference(
                None, "099", "Government Polytechnic, New College", connection,
                create_if_missing=True,
            )
            self.assertEqual(college["college_code"], "099")
            self.assertEqual(college["name"], "Government Polytechnic, New College")
            again = ImportCenterWindow._college_reference(
                None, "099", "Government Polytechnic, New College", connection,
                create_if_missing=True,
            )
            self.assertEqual(again["id"], college["id"])
            count = connection.execute(
                "SELECT COUNT(*) FROM colleges WHERE college_code='099'"
            ).fetchone()[0]
            self.assertEqual(count, 1)

    def test_auto_create_rejects_college_name_and_code_conflict(self):
        with get_connection(self.db_path) as connection:
            CollegeRepository(connection).create(CollegeService._normalize({
                **SAMPLE, "college_code": "010", "name": "Existing College"
            }))
            with self.assertRaisesRegex(ValueError, "already belongs to college code"):
                ImportCenterWindow._college_reference(
                    None, "011", "Existing College", connection, create_if_missing=True
                )


if __name__ == "__main__":
    unittest.main()
