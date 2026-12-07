from __future__ import annotations

import os
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from ipsgm.config import get_database_path


class DatabaseBackupService:
    """Creates verified SQLite backups and safely restores a selected backup."""

    REQUIRED_TABLES = {"schema_migrations", "colleges", "students", "events"}

    def __init__(self, database_path: str | Path | None = None):
        self.database_path = Path(database_path) if database_path is not None else get_database_path()

    @staticmethod
    def _same_file(first: Path, second: Path) -> bool:
        return first.expanduser().resolve() == second.expanduser().resolve()

    @classmethod
    def _validate_database(cls, path: Path) -> None:
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError("The selected file is missing or empty.")
        uri = path.resolve().as_uri() + "?mode=ro"
        try:
            with sqlite3.connect(uri, uri=True) as connection:
                integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise ValueError(f"SQLite integrity check failed: {integrity}")
                tables = {
                    row[0] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                missing = cls.REQUIRED_TABLES - tables
                if missing:
                    raise ValueError(
                        "This is not a valid IPSGM database. Missing tables: "
                        + ", ".join(sorted(missing))
                    )
                versions = connection.execute(
                    "SELECT COUNT(*) FROM schema_migrations"
                ).fetchone()[0]
                if versions < 1:
                    raise ValueError("The selected database has no applied migrations.")
                foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
                if foreign_key_errors:
                    raise ValueError(
                        f"Database contains {len(foreign_key_errors)} foreign-key violation(s)."
                    )
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"Could not read a valid SQLite database: {exc}") from exc

    @staticmethod
    def _copy_database(source_path: Path, destination_path: Path) -> None:
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        source = sqlite3.connect(source_path, timeout=10.0)
        destination = sqlite3.connect(destination_path)
        try:
            source.backup(destination)
            destination.commit()
        finally:
            destination.close()
            source.close()

    def create_backup(self, destination: str | Path) -> Path:
        target = Path(destination).expanduser()
        if self._same_file(target, self.database_path):
            raise ValueError("Choose a different file from the active database.")
        if not self.database_path.is_file():
            raise FileNotFoundError(f"Active database not found: {self.database_path}")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".tmp")
        try:
            temporary.unlink(missing_ok=True)
            self._copy_database(self.database_path, temporary)
            self._validate_database(temporary)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def restore_backup(self, backup: str | Path) -> Path:
        source = Path(backup).expanduser()
        if self._same_file(source, self.database_path):
            raise ValueError("The selected file is already the active database.")
        self._validate_database(source)
        if not self.database_path.is_file():
            raise FileNotFoundError(f"Active database not found: {self.database_path}")

        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        safety_backup = self.database_path.with_name(
            f"{self.database_path.stem}.before-restore-{timestamp}.sqlite3"
        )
        staged = self.database_path.with_name(self.database_path.name + ".restore-tmp")
        if safety_backup.exists():
            raise FileExistsError(f"Safety backup already exists: {safety_backup}")
        try:
            self._copy_database(self.database_path, safety_backup)
            self._validate_database(safety_backup)
            self._copy_database(source, staged)
            self._validate_database(staged)
            os.replace(staged, self.database_path)
            Path(str(self.database_path) + "-wal").unlink(missing_ok=True)
            Path(str(self.database_path) + "-shm").unlink(missing_ok=True)
        finally:
            staged.unlink(missing_ok=True)
        return safety_backup
