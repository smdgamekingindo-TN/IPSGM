from __future__ import annotations

import sqlite3


class ParticipantAssignmentRepository:
    """Persistence for operator-managed participant-to-event assignments."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def create(self, student_id: int, event_id: int, level_id: int, chest_number: str) -> int:
        cursor = self.connection.execute(
            """INSERT INTO event_assignments
               (student_id, event_id, competition_level_id, chest_number)
               VALUES (?, ?, ?, NULL)""",
            (student_id, event_id, level_id),
        )
        assignment_id = int(cursor.lastrowid)
        college_id = self.connection.execute(
            "SELECT college_id FROM students WHERE id=?", (student_id,)
        ).fetchone()["college_id"]
        self.connection.execute(
            """INSERT INTO event_chest_numbers
               (assignment_id, college_id, event_id, competition_level_id, chest_number)
               VALUES (?, ?, ?, ?, ?)""",
            (assignment_id, college_id, event_id, level_id, chest_number),
        )
        return assignment_id

    def list_for_student(self, student_id: int, level_id: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """SELECT a.*, e.event_code, e.event_name, e.sport_type, e.event_type, e.gender_category
               FROM event_assignments a
               JOIN events e ON e.id=a.event_id
               WHERE a.student_id=? AND a.competition_level_id=? AND a.is_active=1
               ORDER BY e.event_name COLLATE NOCASE""",
            (student_id, level_id),
        ).fetchall()

    def list_assignments(
        self,
        *,
        college_id: int | None = None,
        event_id: int | None = None,
        level_id: int | None = None,
        search: str = "",
    ) -> list[sqlite3.Row]:
        clauses = ["a.is_active=1", "s.is_active=1"]
        params: list[object] = []
        if college_id is not None:
            clauses.append("s.college_id=?")
            params.append(college_id)
        if event_id is not None:
            clauses.append("a.event_id=?")
            params.append(event_id)
        if level_id is not None:
            clauses.append("a.competition_level_id=?")
            params.append(level_id)
        if search.strip():
            term = f"%{search.strip()}%"
            clauses.append("(s.pin_number LIKE ? OR s.participant_name LIKE ? OR cn.chest_number LIKE ?)")
            params.extend((term, term, term))
        return self.connection.execute(
            """SELECT a.id, COALESCE(cn.chest_number, a.chest_number) AS chest_number, a.assigned_at,
                      s.id AS student_id, s.pin_number, s.participant_name,
                      c.id AS college_id, c.college_code, c.name AS college_name,
                      e.id AS event_id, e.event_code, e.event_name, e.sport_type,
                      e.event_type, cl.code AS competition_level
               FROM event_assignments a
               JOIN students s ON s.id=a.student_id
               JOIN colleges c ON c.id=s.college_id
               JOIN events e ON e.id=a.event_id
               JOIN competition_levels cl ON cl.id=a.competition_level_id
               LEFT JOIN event_chest_numbers cn ON cn.assignment_id=a.id
               WHERE """ + " AND ".join(clauses) +
            " ORDER BY c.college_code, e.event_name, s.participant_name COLLATE NOCASE",
            params,
        ).fetchall()

    def unassign(self, assignment_id: int) -> bool:
        cursor = self.connection.execute(
            """UPDATE event_assignments
               SET is_active=0, updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND is_active=1""",
            (assignment_id,),
        )
        if cursor.rowcount == 1:
            self.connection.execute("DELETE FROM event_chest_numbers WHERE assignment_id=?", (assignment_id,))
        return cursor.rowcount == 1
