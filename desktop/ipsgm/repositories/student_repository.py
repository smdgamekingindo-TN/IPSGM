from __future__ import annotations

import re
import sqlite3
from typing import Any


def student_mobile(value: Any) -> str | None:
    """Keep phone numbers as text, dropping only spreadsheet decimal padding."""
    text = "" if value is None else str(value).strip()
    return re.sub(r"^([0-9]+)\.0+$", r"\1", text) or None


class StudentRepository:
    """Persistence for college-owned student identities."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def create(self, data: dict[str, Any]) -> int:
        cursor = self.connection.execute(
            """INSERT INTO students (
                college_id, pin_number, participant_name, gender, date_of_birth,
                year_or_branch, branch_department, year_of_study, mobile, regular_student, industrial_training,
                industrial_training_in_academic_schedule, source_import_batch
            ) VALUES (
                :college_id, :pin_number, :participant_name, :gender, :date_of_birth,
                :year_or_branch, :branch_department, :year_of_study, :mobile, :regular_student, :industrial_training,
                :industrial_training_in_academic_schedule, :source_import_batch
            )""",
            {**data, "mobile": student_mobile(data.get("mobile"))},
        )
        return int(cursor.lastrowid)

    def get(self, student_id: int) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM students WHERE id = ?", (student_id,)
        ).fetchone()

    def find_by_pin(self, college_id: int, pin_number: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM students WHERE college_id = ? AND pin_number = ?",
            (college_id, pin_number.strip().upper()),
        ).fetchone()

    def list(self, college_id: int | None = None, search: str = "") -> list[sqlite3.Row]:
        clauses = ["s.is_active = 1"]
        params: list[Any] = []
        if college_id is not None:
            clauses.append("s.college_id = ?")
            params.append(college_id)
        if search.strip():
            term = f"%{search.strip()}%"
            clauses.append("(s.pin_number LIKE ? OR s.participant_name LIKE ?)")
            params.extend([term, term])
        return self.connection.execute(
            """SELECT s.*, c.college_code, c.name AS college_name
               FROM students s JOIN colleges c ON c.id = s.college_id
               WHERE """ + " AND ".join(clauses) + """
               ORDER BY s.participant_name COLLATE NOCASE""",
            params,
        ).fetchall()

    def update(self, student_id: int, data: dict[str, Any]) -> bool:
        cursor = self.connection.execute(
            """UPDATE students SET
                pin_number=:pin_number, participant_name=:participant_name, gender=:gender,
                date_of_birth=:date_of_birth, year_or_branch=:year_or_branch,
                branch_department=:branch_department, year_of_study=:year_of_study,
                mobile=:mobile, regular_student=:regular_student,
                industrial_training=:industrial_training,
                industrial_training_in_academic_schedule=:industrial_training_in_academic_schedule,
                updated_at=CURRENT_TIMESTAMP
               WHERE id=:id AND is_active=1""",
            {**data, "mobile": student_mobile(data.get("mobile")), "id": student_id},
        )
        return cursor.rowcount == 1


    def set_approval_status(self, student_id: int, status: str) -> bool:
        if status not in {"PENDING", "APPROVED", "REJECTED"}:
            raise ValueError("Invalid student approval status.")
        cursor = self.connection.execute(
            "UPDATE students SET approval_status=?, updated_at=CURRENT_TIMESTAMP WHERE id=? AND is_active=1",
            (status, student_id),
        )
        return cursor.rowcount == 1

    def deactivate(self, student_id: int) -> bool:
        cursor = self.connection.execute(
            """UPDATE students SET is_active=0, updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND is_active=1""",
            (student_id,),
        )
        return cursor.rowcount == 1
