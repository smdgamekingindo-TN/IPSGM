from __future__ import annotations

import sqlite3
from typing import Any
import re

from ipsgm.database.record_deletion import delete_record_tree
from ipsgm.database.migrations import run_migrations


class StaffService:
    """Maintains college-supplied faculty records and their event assignments."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        # Importing staff events must never rely on an old database schema.
        # The runner is idempotent and applies 0020 on existing installations.
        run_migrations(self.connection)
        self.ensure_staff_event_catalogue()

    def ensure_staff_event_catalogue(self) -> None:
        """Repair missing official staff events even if an old DB marked migration 0020 applied."""
        events = (
            ("staff-men-table-tennis-singles", "Table Tennis Singles", "Male", "staff-tt-singles"),
            ("staff-men-table-tennis-doubles", "Table Tennis Doubles", "Male", "staff-tt-doubles"),
            ("staff-men-badminton-singles", "Badminton Singles", "Male", "staff-badminton-singles"),
            ("staff-men-badminton-doubles", "Badminton Doubles", "Male", "staff-badminton-doubles"),
            ("staff-women-table-tennis-singles", "Table Tennis Singles", "Female", "staff-tt-singles"),
            ("staff-women-table-tennis-doubles", "Table Tennis Doubles", "Female", "staff-tt-doubles"),
            ("staff-women-badminton-singles", "Badminton Singles", "Female", "staff-badminton-singles"),
            ("staff-women-badminton-doubles", "Badminton Doubles", "Female", "staff-badminton-doubles"),
        )
        for event_code, event_name, gender, short_code in events:
            self.connection.execute(
                """INSERT INTO staff_events (event_code,event_name,gender_category,chest_short_code)
                   SELECT ?,?,?,? WHERE NOT EXISTS (
                       SELECT 1 FROM staff_events WHERE event_code=?
                   )""",
                (event_code, event_name, gender, short_code, event_code),
            )
            self.connection.execute(
                """INSERT INTO staff_event_participation_limits
                   (staff_event_id,max_on_field,max_substitutes,source_page)
                   SELECT id,3,0,8 FROM staff_events
                   WHERE event_code=? AND NOT EXISTS (
                       SELECT 1 FROM staff_event_participation_limits l
                       WHERE l.staff_event_id=staff_events.id
                   )""",
                (event_code,),
            )


    def create_staff(self, *, college_id: int, full_name: str, staff_category: str,
                     gender: str | None = None, staff_code: str | None = None,
                     designation: str | None = None, mobile: str | None = None) -> int:
        name = " ".join(str(full_name or "").split())
        category = str(staff_category or "").strip().upper()
        normalized_gender = str(gender or "").strip().title() or None
        if not name:
            raise ValueError("Staff name is required.")
        if category not in {"PARTICIPATING_FACULTY", "OFFICIATING"}:
            raise ValueError("Staff category must be Participating Faculty or Officiating.")
        if normalized_gender not in {None, "Male", "Female", "Other"}:
            raise ValueError("Staff gender must be Male or Female.")
        college = self.connection.execute(
            "SELECT id FROM colleges WHERE id=? AND is_active=1", (college_id,)
        ).fetchone()
        if college is None:
            raise ValueError("Select an active college.")
        cursor = self.connection.execute(
            """INSERT INTO staff_members
               (college_id, staff_code, full_name, gender, designation, mobile, staff_category)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (college_id, staff_code, name, normalized_gender, designation, mobile, category),
        )
        return int(cursor.lastrowid)

    def list_staff(self, college_id: int | None = None, search: str = ""):
        sql = """SELECT s.*, c.college_code, c.name AS college_name
                 FROM staff_members s JOIN colleges c ON c.id=s.college_id
                 WHERE s.is_active=1"""
        params: list[Any] = []
        if college_id is not None:
            sql += " AND s.college_id=?"
            params.append(college_id)
        if search.strip():
            term = f"%{search.strip()}%"
            sql += " AND (s.full_name LIKE ? OR s.staff_code LIKE ? OR s.mobile LIKE ?)"
            params.extend([term, term, term])
        return self.connection.execute(sql + " ORDER BY c.college_code, s.full_name COLLATE NOCASE", params).fetchall()

    def list_staff_events(self, gender: str | None = None):
        if gender:
            normalized_gender = self._normalize_gender(gender)
            return self.connection.execute(
                """SELECT * FROM staff_events
                   WHERE is_active=1 AND lower(gender_category)=lower(?)
                   ORDER BY event_name""",
                (normalized_gender,),
            ).fetchall()
        return self.connection.execute(
            "SELECT * FROM staff_events WHERE is_active=1 ORDER BY gender_category, event_name"
        ).fetchall()

    @staticmethod
    def _normalize_gender(value: str | None) -> str:
        normalized = str(value or "").strip().casefold()
        if normalized in {"m", "male", "men", "man", "boy", "boys"}:
            return "Male"
        if normalized in {"f", "female", "women", "woman", "girl", "girls"}:
            return "Female"
        if normalized in {"other", "others"}:
            return "Other"
        return str(value or "").strip().title()

    @staticmethod
    def split_staff_game_labels(value: Any) -> list[str]:
        """Split comma, semicolon, pipe or newline-separated staff game choices."""
        if value is None:
            return []
        return [part.strip() for part in re.split(r"[,;|\\n]+", str(value)) if part.strip()]

    @staticmethod
    def _normalize_event_label(value: str) -> str:
        return "".join(character for character in str(value or "").casefold() if character.isalnum())

    @classmethod
    def _staff_event_alias(cls, label: str) -> str | None:
        """Map workbook wording and common abbreviations to official event variants."""
        key = cls._normalize_event_label(label)
        aliases = {
            # Badminton
            "badminton": "badmintonsingles",
            "badmintonsingle": "badmintonsingles",
            "badmintonsingles": "badmintonsingles",
            "baddy": "badmintonsingles",
            "shuttlebadminton": "badmintonsingles",
            "badmintondouble": "badmintondoubles",
            "badmintondoubles": "badmintondoubles",
            # Table tennis
            "tabletennis": "tabletennissingles",
            "tt": "tabletennissingles",
            "pingpong": "tabletennissingles",
            "tabletennissingle": "tabletennissingles",
            "tabletennissingles": "tabletennissingles",
            "tabletennisdouble": "tabletennisdoubles",
            "tabletennisdoubles": "tabletennisdoubles",
        }
        return aliases.get(key)

    def find_staff_events(self, label: str, gender: str | None):
        """Resolve workbook labels through explicit aliases and official event records."""
        normalized = self._normalize_event_label(label)
        if not normalized:
            return []
        normalized_gender = self._normalize_gender(gender)
        canonical = self._staff_event_alias(label) or normalized
        rows = self.list_staff_events(normalized_gender)
        matches = [
            row for row in rows
            if canonical in {
                self._normalize_event_label(row["event_name"]),
                self._normalize_event_label(row["event_code"]),
                self._normalize_event_label(row["chest_short_code"]),
            }
        ]
        return matches if len(matches) == 1 else []

    def find_staff_event(self, label: str, gender: str | None):
        """Backward-compatible exact single-event resolver."""
        matches = self.find_staff_events(label, gender)
        return matches[0] if len(matches) == 1 else None

    def assign_event(self, *, staff_id: int, staff_event_id: int, competition_level: str) -> int:
        staff = self.connection.execute(
            "SELECT * FROM staff_members WHERE id=? AND is_active=1", (staff_id,)
        ).fetchone()
        if staff is None:
            raise ValueError("Active staff member not found.")
        if staff["staff_category"] != "PARTICIPATING_FACULTY":
            raise ValueError("Only participating faculty can be assigned to staff games.")
        event = self.connection.execute(
            "SELECT * FROM staff_events WHERE id=? AND is_active=1", (staff_event_id,)
        ).fetchone()
        if event is None:
            raise ValueError("Active staff event not found.")
        if staff["gender"] != event["gender_category"]:
            raise ValueError("Staff gender does not match this staff event.")
        level = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code=?",
            (str(competition_level).strip().upper(),),
        ).fetchone()
        if level is None:
            raise ValueError("Competition level must be Regional or State.")
        limit = self.connection.execute(
            """SELECT max_on_field, max_substitutes
               FROM staff_event_participation_limits WHERE staff_event_id=?""",
            (staff_event_id,),
        ).fetchone()
        if limit is not None:
            current_count = self.connection.execute(
                """SELECT COUNT(*) FROM staff_event_assignments a
                   JOIN staff_members s ON s.id=a.staff_id
                   WHERE s.college_id=? AND s.is_active=1 AND a.staff_event_id=?
                     AND a.competition_level_id=?""",
                (staff["college_id"], staff_event_id, level["id"]),
            ).fetchone()[0]
            capacity = int(limit["max_on_field"]) + int(limit["max_substitutes"])
            if current_count >= capacity:
                raise ValueError(
                    f"College staff-event limit reached ({current_count}/{capacity})."
                )
        cursor = self.connection.execute(
            """INSERT INTO staff_event_assignments
               (staff_id, staff_event_id, competition_level_id)
               VALUES (?, ?, ?)""",
            (staff_id, staff_event_id, level["id"]),
        )
        return int(cursor.lastrowid)

    def update_staff(self, staff_id: int, *, college_id: int, full_name: str,
                     staff_category: str, gender: str | None = None,
                     staff_code: str | None = None, designation: str | None = None,
                     mobile: str | None = None) -> bool:
        name = " ".join(str(full_name or "").split())
        category = str(staff_category or "").strip().upper()
        normalized_gender = str(gender or "").strip().title() or None
        if not name:
            raise ValueError("Staff name is required.")
        if category not in {"PARTICIPATING_FACULTY", "OFFICIATING"}:
            raise ValueError("Staff category must be Participating Faculty or Officiating.")
        if normalized_gender not in {None, "Male", "Female", "Other"}:
            raise ValueError("Staff gender must be Male, Female or Other.")
        college = self.connection.execute(
            "SELECT id FROM colleges WHERE id=? AND is_active=1", (college_id,)
        ).fetchone()
        if college is None:
            raise ValueError("Select an active college.")
        cursor = self.connection.execute(
            """UPDATE staff_members
               SET college_id=?, staff_code=?, full_name=?, gender=?, designation=?,
                   mobile=?, staff_category=?, updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND is_active=1""",
            (college_id, staff_code, name, normalized_gender, designation, mobile,
             category, int(staff_id)),
        )
        if cursor.rowcount != 1:
            raise ValueError("Active staff record not found.")
        return True

    def approve_staff(self, staff_id: int) -> bool:
        cursor = self.connection.execute(
            """UPDATE staff_members SET approval_status='APPROVED',
               updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND is_active=1 AND approval_status='PENDING'""",
            (int(staff_id),),
        )
        if cursor.rowcount != 1:
            raise ValueError("Pending active staff record not found.")
        return True

    def reject_staff(self, staff_id: int) -> bool:
        cursor = self.connection.execute(
            """UPDATE staff_members SET approval_status='REJECTED',
               updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND is_active=1 AND approval_status!='REJECTED'""",
            (int(staff_id),),
        )
        if cursor.rowcount != 1:
            raise ValueError("Active staff record not found or already rejected.")
        return True

    def delete_staff(self, staff_id: int) -> bool:
        if not delete_record_tree(self.connection, "staff_members", "id", int(staff_id)):
            raise ValueError("Staff record not found.")
        return True
