from __future__ import annotations

import sqlite3
from typing import Any


class CollegeRepository:
    """SQLite persistence operations for colleges."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def create(self, data: dict[str, Any]) -> int:
        cursor = self.connection.execute(
            """INSERT INTO colleges
               (college_code, name, district, address, contact_person, contact_phone, contact_email, student_strength)
               VALUES (:college_code, :name, :district, :address, :contact_person, :contact_phone, :contact_email, :student_strength)""",
            data,
        )
        return int(cursor.lastrowid)

    def get(self, college_id: int) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM colleges WHERE id = ?", (college_id,)
        ).fetchone()

    def list(self, search: str = "", include_inactive: bool = False) -> list[sqlite3.Row]:
        clauses = []
        params: list[Any] = []
        if not include_inactive:
            clauses.append("is_active = 1")
        if search.strip():
            clauses.append("(college_code LIKE ? OR name LIKE ? OR district LIKE ?)")
            term = f"%{search.strip()}%"
            params.extend([term, term, term])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self.connection.execute(
            f"SELECT * FROM colleges {where} ORDER BY name COLLATE NOCASE", params
        ).fetchall()

    def update(self, college_id: int, data: dict[str, Any]) -> bool:
        cursor = self.connection.execute(
            """UPDATE colleges SET
               college_code=:college_code, name=:name, district=:district,
               address=:address, contact_person=:contact_person,
               contact_phone=CASE WHEN :keep_phone THEN contact_phone ELSE :contact_phone END,
               contact_email=:contact_email, student_strength=:student_strength,
               updated_at=CURRENT_TIMESTAMP
               WHERE id=:id AND is_active=1""",
            {"keep_phone": False, **data, "id": college_id},
        )
        return cursor.rowcount == 1

    def deactivate(self, college_id: int) -> bool:
        cursor = self.connection.execute(
            """UPDATE colleges SET is_active=0, updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND is_active=1""",
            (college_id,),
        )
        return cursor.rowcount == 1
