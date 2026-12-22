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

    def import_colleges(self, records, first_row=2):
        """Keep one workbook in a single transaction and skip duplicate codes."""
        imported = skipped = 0
        with get_connection() as connection:
            repository = CollegeRepository(connection)
            codes = {row[0].strip().upper() for row in connection.execute(
                "SELECT college_code FROM colleges"
            )}
            for number, record in enumerate(records, start=first_row):
                try:
                    data = self._normalize(record)
                except ValueError as exc:
                    raise ValueError(f"Row {number}: {exc} No colleges were imported.") from exc
                if data["college_code"] in codes:
                    skipped += 1
                    continue
                repository.create(data)
                codes.add(data["college_code"])
                imported += 1
        return {"imported": imported, "skipped": skipped}

    def list_colleges(self, search: str = "", include_inactive: bool = False):
        with get_connection() as connection:
            rows = CollegeRepository(connection).list(search, include_inactive)
            # The built-in host campus is an internal accommodation record,
            # not a participating college to be imported, approved or billed.
            return [
                dict(row) for row in rows
                if str(row["college_code"]).upper() != "HOST-AP-KKD"
            ]

    def get_college(self, college_id: int):
        with get_connection() as connection:
            row = CollegeRepository(connection).get(college_id)
            return dict(row) if row else None

    def update_college(self, college_id: int, data: dict[str, Any]) -> None:
        normalized = self._normalize(data)
        try:
            with get_connection() as connection:
                normalized["keep_phone"] = "contact_phone" not in data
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
                if connection.execute(
                    "SELECT 1 FROM colleges WHERE id=?", (int(college_id),)
                ).fetchone() is None:
                    raise ValueError("College was not found.")

                tables = [
                    row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                ]
                foreign_keys = {}
                primary_keys = {}
                for table in tables:
                    safe = table.replace('"', '""')
                    foreign_keys[table] = connection.execute(
                        f'PRAGMA foreign_key_list("{safe}")'
                    ).fetchall()
                    info = connection.execute(f'PRAGMA table_info("{safe}")').fetchall()
                    primary_keys[table] = [
                        item["name"] for item in sorted(
                            (column for column in info if column["pk"]),
                            key=lambda column: column["pk"],
                        )
                    ]

                deleted = set()

                def identity_for(table: str, row: sqlite3.Row):
                    keys = primary_keys[table]
                    if keys:
                        return ("pk", tuple(row[key] for key in keys))
                    return ("rowid", row["rowid"])

                def fetch_row(table: str, identity):
                    safe = table.replace('"', '""')
                    kind, values = identity
                    if kind == "pk":
                        keys = primary_keys[table]
                        where = " AND ".join(f'"{key.replace(chr(34), chr(34)*2)}"=?' for key in keys)
                        return connection.execute(
                            f'SELECT * FROM "{safe}" WHERE {where}', tuple(values)
                        ).fetchone()
                    return connection.execute(
                        f'SELECT rowid, * FROM "{safe}" WHERE rowid=?', (values,)
                    ).fetchone()

                def delete_row(table: str, identity) -> None:
                    marker = (table, identity)
                    if marker in deleted:
                        return
                    deleted.add(marker)
                    row = fetch_row(table, identity)
                    if row is None:
                        return
                    safe_parent = table.replace('"', '""')
                    for child_table in tables:
                        safe_child = child_table.replace('"', '""')
                        for fk in foreign_keys[child_table]:
                            if fk["table"] != table:
                                continue
                            parent_column = fk["to"] or "id"
                            child_column = fk["from"]
                            if parent_column not in row.keys():
                                continue
                            children = connection.execute(
                                f'SELECT rowid, * FROM "{safe_child}" WHERE "{child_column}"=?',
                                (row[parent_column],),
                            ).fetchall()
                            for child in children:
                                delete_row(child_table, identity_for(child_table, child))

                    if table == "colleges":
                        for child_table in tables:
                            safe_child = child_table.replace('"', '""')
                            columns = {
                                item["name"] for item in connection.execute(
                                    f'PRAGMA table_info("{safe_child}")'
                                ).fetchall()
                            }
                            if child_table == "colleges" or "college_id" not in columns:
                                continue
                            children = connection.execute(
                                f'SELECT rowid, * FROM "{safe_child}" WHERE college_id=?',
                                (row["id"],),
                            ).fetchall()
                            for child in children:
                                delete_row(child_table, identity_for(child_table, child))

                    kind, values = identity
                    if kind == "pk":
                        keys = primary_keys[table]
                        where = " AND ".join(f'"{key.replace(chr(34), chr(34)*2)}"=?' for key in keys)
                        connection.execute(
                            f'DELETE FROM "{safe_parent}" WHERE {where}', tuple(values)
                        )
                    else:
                        connection.execute(
                            f'DELETE FROM "{safe_parent}" WHERE rowid=?', (values,)
                        )

                delete_row("colleges", ("pk", (int(college_id),)))
                connection.execute("RELEASE SAVEPOINT delete_college")
            except Exception:
                connection.execute("ROLLBACK TO SAVEPOINT delete_college")
                connection.execute("RELEASE SAVEPOINT delete_college")
                raise
