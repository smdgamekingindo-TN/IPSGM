import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "desktop"))

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from mobile.backup import create_backup, restore_backup


class MobileDatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.database = self.root / "ipsgm.sqlite3"
        self.backup_dir = self.root / "backups"
        migrations = ROOT / "desktop" / "migrations"
        with get_connection(self.database) as db:
            run_migrations(db, migrations)
            db.execute(
                "INSERT INTO colleges (college_code, name) VALUES ('910', 'Backup Test College')"
            )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_backup_and_restore_round_trip(self):
        backup = create_backup(self.database, self.backup_dir)
        with get_connection(self.database) as db:
            db.execute("DELETE FROM colleges WHERE college_code='910'")
            db.execute(
                "INSERT INTO colleges (college_code, name) VALUES ('911', 'Changed College')"
            )

        safety = restore_backup(backup, self.database, self.backup_dir)
        with get_connection(self.database) as db:
            names = [
                row["name"] for row in db.execute(
                    "SELECT name FROM colleges WHERE college_code IN ('910','911') ORDER BY college_code"
                )
            ]
        self.assertEqual(names, ["Backup Test College"])
        self.assertIsNotNone(safety)
        self.assertTrue(safety.exists())

    def test_invalid_backup_is_rejected_without_changing_database(self):
        invalid = self.backup_dir / "invalid.sqlite3"
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        invalid.write_text("not a sqlite database", encoding="utf-8")
        with self.assertRaises(Exception):
            restore_backup(invalid, self.database, self.backup_dir)
        with get_connection(self.database) as db:
            row = db.execute(
                "SELECT name FROM colleges WHERE college_code='910'"
            ).fetchone()
        self.assertEqual(row["name"], "Backup Test College")


if __name__ == "__main__":
    unittest.main()
