import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import MIGRATIONS_DIR, run_migrations
from ipsgm.services.database_backup_service import DatabaseBackupService


class DatabaseBackupServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.database_path = root / "active.sqlite3"
        self.backup_path = root / "backups" / "ipsgm-backup.sqlite3"
        with get_connection(self.database_path) as connection:
            run_migrations(connection, Path(__file__).resolve().parents[1] / "migrations")
            connection.execute(
                "INSERT INTO colleges (college_code, name) VALUES ('010', 'Original College')"
            )
        self.service = DatabaseBackupService(self.database_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def college_names(self, path):
        with get_connection(path) as connection:
            return [
                row["name"] for row in connection.execute(
                    "SELECT name FROM colleges ORDER BY college_code"
                )
            ]

    def test_backup_is_a_verified_standalone_database(self):
        result = self.service.create_backup(self.backup_path)
        self.assertEqual(result, self.backup_path)
        self.assertTrue(self.backup_path.is_file())
        self.assertEqual(self.college_names(self.backup_path), ["Original College"])

    def test_restore_replaces_active_database_and_keeps_pre_restore_safety_backup(self):
        self.service.create_backup(self.backup_path)
        with get_connection(self.database_path) as connection:
            connection.execute(
                "INSERT INTO colleges (college_code, name) VALUES ('020', 'Later College')"
            )

        safety_backup = self.service.restore_backup(self.backup_path)

        self.assertTrue(safety_backup.is_file())
        self.assertIn("before-restore-", safety_backup.name)
        self.assertEqual(self.college_names(self.database_path), ["Original College"])
        self.assertEqual(
            self.college_names(safety_backup),
            ["Original College", "Later College"],
        )

    def test_invalid_backup_is_rejected_without_changing_active_database(self):
        invalid = Path(self.temp_dir.name) / "not-a-database.sqlite3"
        invalid.write_text("not sqlite", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "valid SQLite database"):
            self.service.restore_backup(invalid)
        self.assertEqual(self.college_names(self.database_path), ["Original College"])

    def test_backup_cannot_overwrite_active_database(self):
        with self.assertRaisesRegex(ValueError, "different file"):
            self.service.create_backup(self.database_path)

    def test_restore_cannot_use_active_database_as_backup(self):
        with self.assertRaisesRegex(ValueError, "already the active database"):
            self.service.restore_backup(self.database_path)

    def test_restore_of_older_backup_runs_missing_migrations(self):
        old_dir = Path(self.temp_dir.name) / "old-migrations"
        old_dir.mkdir()
        for migration in sorted(MIGRATIONS_DIR.glob("[0-9]*.sql")):
            if migration.name >= "0011_payment_records.sql":
                continue
            shutil.copy2(migration, old_dir / migration.name)
        old_backup = Path(self.temp_dir.name) / "old-backup.sqlite3"
        connection = sqlite3.connect(old_backup)
        try:
            connection.row_factory = sqlite3.Row
            run_migrations(connection, old_dir)
            connection.execute(
                "INSERT INTO colleges (college_code, name) VALUES ('030', 'Old Backup College')"
            )
            connection.commit()
        finally:
            connection.close()

        self.service.restore_backup(old_backup)
        connection = sqlite3.connect(self.database_path)
        try:
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            applied = {
                row[0] for row in connection.execute(
                    "SELECT version FROM schema_migrations"
                )
            }
        finally:
            connection.close()
        self.assertIn("payment_records", tables)
        self.assertIn("0011_payment_records.sql", applied)
        self.assertIn("0015_staff_approval_status.sql", applied)

    def test_restore_rejects_backup_with_unknown_future_migration(self):
        future_backup = Path(self.temp_dir.name) / "future-backup.sqlite3"
        self.service.create_backup(future_backup)
        connection = sqlite3.connect(future_backup)
        try:
            connection.execute(
                "INSERT INTO schema_migrations(version) VALUES ('0099_from_future.sql')"
            )
            connection.commit()
        finally:
            connection.close()
        before = self.college_names(self.database_path)
        with self.assertRaisesRegex(ValueError, "newer or incompatible"):
            self.service.restore_backup(future_backup)
        self.assertEqual(self.college_names(self.database_path), before)


if __name__ == "__main__":
    unittest.main()
