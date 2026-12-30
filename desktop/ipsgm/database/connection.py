import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ipsgm.config import get_database_path


# A new token invalidates desktop views without holding a connection open
# (database restore replaces the file). Multiple commits can share one repaint.
_revision = object()


def data_revision():
    return _revision


def notify_data_change():
    global _revision
    _revision = object()


def connect(database_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(database_path) if database_path is not None else get_database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


@contextmanager
def get_connection(database_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    connection = connect(database_path)
    try:
        yield connection
        connection.commit()
        if database_path is None and connection.total_changes:
            notify_data_change()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
