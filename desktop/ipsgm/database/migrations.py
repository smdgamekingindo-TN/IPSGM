import logging
import sqlite3
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def resource_path(relative_path: str) -> Path:
    """Resolve bundled resources in PyInstaller and source checkouts."""
    bundle_root = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and bundle_root:
        return Path(bundle_root) / relative_path
    return Path(__file__).resolve().parents[2] / relative_path


MIGRATIONS_DIR = resource_path("migrations")


def run_migrations(connection: sqlite3.Connection, migrations_dir: Path | None = None) -> list[str]:
    directory = Path(migrations_dir) if migrations_dir is not None else MIGRATIONS_DIR
    migration_files = sorted(directory.glob("[0-9]*.sql")) if directory.is_dir() else []
    if not migration_files:
        raise RuntimeError(
            f"No database migration files were found in '{directory}'. "
            "The application cannot safely initialize its database."
        )
    connection.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    applied = {row["version"] for row in connection.execute("SELECT version FROM schema_migrations")}
    newly_applied = []
    for migration in migration_files:
        version = migration.name
        if version in applied:
            continue
        sql = migration.read_text(encoding="utf-8")
        try:
            connection.executescript(
                "BEGIN IMMEDIATE;\n" + sql
                + "\nINSERT INTO schema_migrations(version) VALUES ('"
                + version.replace("'", "''") + "');\nCOMMIT;"
            )
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            logger.exception("Migration failed: %s", version)
            raise
        newly_applied.append(version)
        logger.info("Applied migration %s", version)
    return newly_applied
