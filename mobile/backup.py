from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


REQUIRED_TABLES = {
    "schema_migrations",
    "colleges",
    "students",
    "events",
    "event_assignments",
    "event_result_entries",
}


def _validate_database(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Backup file is missing or empty.")
    connection = sqlite3.connect(path)
    try:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise ValueError("Database integrity check failed.")
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        missing = REQUIRED_TABLES - tables
        if missing:
            raise ValueError("This file is not a complete IPSGM database.")
        versions = {
            row[0] for row in connection.execute(
                "SELECT version FROM schema_migrations"
            )
        }
        if "0009_individual_result_entries.sql" not in versions:
            raise ValueError("Backup schema is outdated. Update it using a compatible IPSGM version first.")
    finally:
        connection.close()


def create_backup(database_path: str | Path, backup_dir: str | Path) -> Path:
    source_path = Path(database_path)
    destination_dir = Path(backup_dir)
    if not source_path.is_file():
        raise FileNotFoundError("The IPSGM database does not exist yet.")
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    destination = destination_dir / f"ipsgm-backup-{stamp}.sqlite3"
    suffix = 1
    while destination.exists():
        destination = destination_dir / f"ipsgm-backup-{stamp}-{suffix}.sqlite3"
        suffix += 1

    source = sqlite3.connect(source_path)
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
        target.execute("PRAGMA integrity_check")
        target.commit()
    except Exception:
        target.close()
        destination.unlink(missing_ok=True)
        raise
    finally:
        source.close()
        try:
            target.close()
        except Exception:
            pass
    _validate_database(destination)
    return destination


def restore_backup(
    backup_path: str | Path,
    database_path: str | Path,
    backup_dir: str | Path,
) -> Path:
    source_path = Path(backup_path).resolve()
    target_path = Path(database_path).resolve()
    if source_path == target_path:
        raise ValueError("Choose a backup file, not the active database.")
    _validate_database(source_path)
    safety_backup = create_backup(target_path, backup_dir) if target_path.exists() else None

    source = sqlite3.connect(source_path)
    target = sqlite3.connect(target_path)
    try:
        source.backup(target)
        target.execute("PRAGMA integrity_check")
        target.commit()
    except Exception:
        target.close()
        if safety_backup and safety_backup.exists():
            safety = sqlite3.connect(safety_backup)
            recovery = sqlite3.connect(target_path)
            try:
                safety.backup(recovery)
                recovery.commit()
            finally:
                safety.close()
                recovery.close()
        raise
    finally:
        source.close()
        try:
            target.close()
        except Exception:
            pass
    _validate_database(target_path)
    return safety_backup
