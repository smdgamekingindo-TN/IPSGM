from __future__ import annotations

import sqlite3
from typing import Any

from ipsgm.database.connection import get_connection
from ipsgm.repositories.college_repository import CollegeRepository

FIELDS = ("college_code", "name", "district", "address", "contact_person", "contact_phone", "contact_email")


class CollegeService:
    """Validates college input and coordinates SQLite operations."""

    @staticmethod
    def _normalize(data: dict[str, Any]) -> dict[str, str | None]:
        normalized = {field: (str(data.get(field) or "").strip() or None) for field in FIELDS}
        raw_strength = data.get("student_strength")
        if raw_strength in (None, ""):
            normalized["student_strength"] = None
        else:
            try:
                normalized["student_strength"] = int(raw_strength)
            except (TypeError, ValueError) as exc:
                raise ValueError("Total student strength must be a whole number.") from exc
            if normalized["student_strength"] < 0:
                raise ValueError("Total student strength cannot be negative.")
        normalized["college_code"] = (normalized["college_code"] or "").upper()
        normalized["name"] = normalized["name"] or ""
        if not normalized["college_code"]:
            raise ValueError("College code is required.")
        if not normalized["name"]:
            raise ValueError("College name is required.")
        if len(normalized["college_code"]) > 20:
            raise ValueError("College code cannot exceed 20 characters.")
        if len(normalized["name"]) > 200:
            raise ValueError("College name cannot exceed 200 characters.")
        if normalized["contact_email"]:
            from re import fullmatch
            if not fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized["contact_email"]):
                raise ValueError("Enter a valid contact email address.")
        return normalized

    def create_college(self, data: dict[str, Any]) -> int:
        normalized = self._normalize(data)
        try:
            with get_connection() as connection:
                return CollegeRepository(connection).create(normalized)
        except sqlite3.IntegrityError as exc:
            if "colleges.college_code" in str(exc):
                raise ValueError("That college code already exists.") from exc
            raise

    def list_colleges(self, search: str = "", include_inactive: bool = False):
        with get_connection() as connection:
            return [dict(row) for row in CollegeRepository(connection).list(search, include_inactive)]

    def get_college(self, college_id: int):
        with get_connection() as connection:
            row = CollegeRepository(connection).get(college_id)
            return dict(row) if row else None

    def update_college(self, college_id: int, data: dict[str, Any]) -> None:
        normalized = self._normalize(data)
        try:
            with get_connection() as connection:
                if not CollegeRepository(connection).update(college_id, normalized):
                    raise ValueError("College was not found or is inactive.")
        except sqlite3.IntegrityError as exc:
            if "colleges.college_code" in str(exc):
                raise ValueError("That college code already exists.") from exc
            raise

    def deactivate_college(self, college_id: int) -> None:
        with get_connection() as connection:
            if not CollegeRepository(connection).deactivate(college_id):
                raise ValueError("College was not found or is already inactive.")


    def delete_college(self, college_id: int) -> None:
        """Permanently delete a college and every operational record linked to it."""
        with get_connection() as connection:
            connection.execute("SAVEPOINT delete_college")
            try:
                college = connection.execute(
                    "SELECT id FROM colleges WHERE id=?", (int(college_id),)
                ).fetchone()
                if college is None:
                    raise ValueError("College was not found.")

                tables = [
                    row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' "
                        "AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                ]
                foreign_keys = {}
                for table in tables:
                    safe_table = table.replace('"', '""')
                    foreign_keys[table] = connection.execute(
                        f'PRAGMA foreign_key_list("{safe_table}")'
                    ).fetchall()

                deleted = set()

                def delete_row(table: str, rowid: int) -> None:
                    key = (table, int(rowid))
                    if key in deleted:
                        return
                    deleted.add(key)
                    safe_table = table.replace('"', '""')
                    row = connection.execute(
                        f'SELECT * FROM "{safe_table}" WHERE rowid=?', (int(rowid),)
                    ).fetchone()
                    if row is None:
                        return
                    parent_columns = {name for name in row.keys()}
                    for child_table in tables:
                        safe_child = child_table.replace('"', '""')
                        for fk in foreign_keys[child_table]:
                            if fk["table"] != table:
                                continue
                            parent_column = fk["to"] or "id"
                            child_column = fk["from"]
                            if parent_column not in parent_columns:
                                continue
                            value = row[parent_column]
                            child_rows = connection.execute(
                                f'SELECT rowid FROM "{safe_child}" WHERE "{child_column}"=?',
                                (value,),
                            ).fetchall()
                            for child in child_rows:
                                delete_row(child_table, child["rowid"])

                    # Also cover legacy tables that store college_id without a
                    # declared SQLite foreign key.
                    if table == "colleges":
                        for child_table in tables:
                            if child_table == "colleges":
                                continue
                            safe_child = child_table.replace('"', '""')
                            columns = {
                                info["name"] for info in connection.execute(
                                    f'PRAGMA table_info("{safe_child}")'
                                ).fetchall()
                            }
                            if "college_id" not in columns:
                                continue
                            child_rows = connection.execute(
                                f'SELECT rowid FROM "{safe_child}" WHERE college_id=?',
                                (int(row["id"]),),
                            ).fetchall()
                            for child in child_rows:
                                delete_row(child_table, child["rowid"])

                    connection.execute(
                        f'DELETE FROM "{safe_table}" WHERE rowid=?', (int(rowid),)
                    )

                delete_row("colleges", int(college_id))
                connection.execute("RELEASE SAVEPOINT delete_college")
            except Exception:
                connection.execute("ROLLBACK TO SAVEPOINT delete_college")
                connection.execute("RELEASE SAVEPOINT delete_college")
                raise
