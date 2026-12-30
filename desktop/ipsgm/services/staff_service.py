from __future__ import annotations

def _chest_event_short_name(event_name, configured_code, event_code=None):
    """Use concise, recognizable codes for games and athletics events."""
    import re
    name = " ".join(str(event_name or "").casefold().replace("&", " and ").split())
    aliases = {
        "badminton singles": "BDS", "badminton doubles": "BDD",
        "table tennis singles": "TTS", "table tennis doubles": "TTD",
        "badminton": "BAD", "table tennis": "TT", "tennis": "TEN",
        "volleyball": "VOL", "basketball": "BKB", "football": "FTB",
        "kabaddi": "KAB", "kho-kho": "KHO", "kho kho": "KHO",
        "cricket": "CKT", "chess": "CHS", "carrom": "CRM",
        "handball": "HBL", "throwball": "THB", "hockey": "HOC",
        "100m": "100M", "200m": "200M", "400m": "400M", "800m": "800M",
        "1500m": "1500M", "5000m": "5000M", "long jump": "LJ",
        "high jump": "HJ", "triple jump": "TJ", "shot put": "SP",
        "discus throw": "DT", "javelin throw": "JT", "hammer throw": "HT",
        "pole vault": "PV", "4x100m relay": "4X100R", "4x400m relay": "4X400R",
    }
    configured = re.sub(r"[^A-Za-z0-9]", "", str(configured_code or "")).upper()
    if configured and not configured.startswith("STAFF") and len(configured) <= 8:
        return configured
    if name in aliases:
        return aliases[name]
    for label, short_code in aliases.items():
        if name.startswith(label + " "):
            return short_code
    raw_code = re.sub(r"[^A-Za-z0-9]", "", str(event_code or "")).upper()
    words = re.findall(r"[A-Za-z0-9]+", str(event_name or ""))
    if not words:
        return configured or raw_code or "EVT"
    return words[0][:5].upper() if len(words) == 1 else "".join(word[0] for word in words[:5]).upper()


import sqlite3
import secrets
from typing import Any
import re

from ipsgm.database.record_deletion import delete_record_tree
from ipsgm.database.migrations import run_migrations


_UNCHANGED = object()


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
            ("staff-men-cricket", "Cricket", "Male", "staff-cricket"),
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
                "UPDATE staff_events SET is_active=1 WHERE event_code=? AND is_active<>1",
                (event_code,),
            )
            if event_name == "Cricket":
                max_on_field, max_substitutes = 11, 4
            elif "doubles" in event_code:
                max_on_field, max_substitutes = 2, 0
            else:
                max_on_field, max_substitutes = 3, 0
            event_format = "TEAM" if event_name == "Cricket" or "doubles" in event_code else "INDIVIDUAL"
            self.connection.execute(
                """INSERT INTO staff_event_participation_limits
                   (staff_event_id,event_format,max_on_field,max_substitutes,source_page)
                   SELECT id,?,?,?,8 FROM staff_events
                   WHERE event_code=? AND NOT EXISTS (
                       SELECT 1 FROM staff_event_participation_limits l
                       WHERE l.staff_event_id=staff_events.id
                   )""",
                (event_format, max_on_field, max_substitutes, event_code),
            )


    def create_staff(self, *, college_id: int, full_name: str, staff_category: str = "PARTICIPATING_FACULTY",
                     gender: str | None = None, staff_code: str | None = None,
                     designation: str | None = None, mobile: str | None = None,
                     date_of_birth: str | None = None) -> int:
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
               (college_id, staff_code, full_name, gender, designation, mobile, date_of_birth, staff_category)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (college_id, staff_code, name, normalized_gender, designation, mobile, date_of_birth, category),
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
            sql += " AND (s.full_name LIKE ? OR s.staff_code LIKE ?)"
            params.extend([term, term])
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

    def list_staff_event_settings(self):
        """Return each active staff event with its configured individual/team capacity."""
        return self.connection.execute(
            """SELECT e.id, e.event_code, e.event_name, e.gender_category,
                      COALESCE(l.event_format, 'INDIVIDUAL') AS event_format,
                      COALESCE(l.max_on_field, 3) AS max_on_field,
                      COALESCE(l.max_substitutes, 0) AS max_substitutes
               FROM staff_events e
               LEFT JOIN staff_event_participation_limits l ON l.staff_event_id=e.id
               WHERE e.is_active=1
               ORDER BY e.gender_category, e.event_name"""
        ).fetchall()

    def update_staff_event_settings(
        self, *, staff_event_id: int, event_format: str, max_on_field: int, max_substitutes: int = 0
    ) -> None:
        """Configure whether a staff event is individual or team and its roster size."""
        event = self.connection.execute(
            "SELECT id FROM staff_events WHERE id=? AND is_active=1",
            (int(staff_event_id),),
        ).fetchone()
        if event is None:
            raise ValueError("Active staff event not found.")
        normalized_format = str(event_format or "").strip().upper()
        if normalized_format not in {"INDIVIDUAL", "TEAM"}:
            raise ValueError("Event format must be Individual or Team.")
        players = int(max_on_field)
        substitutes = int(max_substitutes)
        if not 1 <= players <= 30:
            raise ValueError("College event limit must be between 1 and 30.")
        if normalized_format == "TEAM" and players < 2:
            raise ValueError("Team events must have at least two players.")
        if normalized_format == "INDIVIDUAL" and substitutes:
            raise ValueError("Individual events cannot have substitutes.")
        if not 0 <= substitutes <= 30:
            raise ValueError("Substitutes must be between 0 and 30.")
        self.connection.execute(
            """INSERT INTO staff_event_participation_limits
                   (staff_event_id, event_format, max_on_field, max_substitutes, source_page)
               VALUES (?, ?, ?, ?, 8)
               ON CONFLICT(staff_event_id) DO UPDATE SET
                   event_format=excluded.event_format,
                   max_on_field=excluded.max_on_field,
                   max_substitutes=excluded.max_substitutes""",
            (int(staff_event_id), normalized_format, players, substitutes),
        )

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
        return [part.strip() for part in re.split(r"[,;|\n]+", str(value)) if part.strip()]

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
            # Common game labels used in college workbooks.
            "khokho": "khokho",
            "cricket": "cricket",
            "kabaddi": "kabaddi",
            "volleyball": "volleyball",
            "ballbadminton": "ballbadminton",
            "chess": "chess",
        }
        return aliases.get(key)

    def find_staff_events(self, label: str, gender: str | None):
        """Resolve workbook labels through explicit aliases and official event records."""
        normalized = self._normalize_event_label(label)
        if not normalized:
            return []
        normalized_gender = self._normalize_gender(gender)
        rows = self.list_staff_events(normalized_gender)
        # Generic racket-sport labels default to Singles. Doubles must be
        # explicitly named in the workbook.
        if normalized in {"badminton", "tabletennis"}:
            normalized += "singles"
        canonical = self._staff_event_alias(label) or normalized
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

    def list_staff_assignments(
        self, *, staff_event_id: int | None = None,
        competition_level: str | None = None,
    ):
        sql = """SELECT a.id AS assignment_id, a.staff_id, a.staff_event_id,
                        cl.code AS level_code, s.staff_code, s.full_name,
                        s.gender, s.staff_category, s.approval_status,
                        s.is_active, s.college_id, c.college_code,
                        c.name AS college_name, e.event_name, e.event_code,
                        e.chest_short_code, cn.chest_number
                 FROM staff_event_assignments a
                 JOIN staff_members s ON s.id=a.staff_id
                 JOIN colleges c ON c.id=s.college_id
                 JOIN staff_events e ON e.id=a.staff_event_id
                 JOIN competition_levels cl ON cl.id=a.competition_level_id
                 LEFT JOIN staff_event_chest_numbers cn ON cn.assignment_id=a.id
                 WHERE s.is_active=1 AND c.is_active=1 AND e.is_active=1"""
        params: list[Any] = []
        if staff_event_id is not None:
            sql += " AND a.staff_event_id=?"
            params.append(int(staff_event_id))
        if competition_level:
            code = str(competition_level).strip().upper()
            if code not in {"REGIONAL", "STATE"}:
                raise ValueError("Competition level must be Regional or State.")
            sql += " AND cl.code=?"
            params.append(code)
        sql += " ORDER BY c.college_code, s.full_name COLLATE NOCASE"
        return self.connection.execute(sql, params).fetchall()

    def _next_staff_chest_number(
        self, college_code: str, event_short_name: str,
        college_id: int, staff_event_id: int, level_id: int,
    ) -> str:
        used = {
            str(row["chest_number"]).rsplit("-", 1)[-1]
            for row in self.connection.execute(
                """SELECT chest_number FROM staff_event_chest_numbers
                   WHERE college_id=? AND staff_event_id=? AND competition_level_id=?""",
                (college_id, staff_event_id, level_id),
            ).fetchall()
        }
        available = [f"{number:02d}" for number in range(1, 30) if f"{number:02d}" not in used]
        if not available:
            raise ValueError("All staff chest numbers 01–29 are allocated for this college, event and level.")
        college_part = re.sub(r"[^A-Za-z0-9]", "", str(college_code)).upper()
        event_part = re.sub(r"[^A-Za-z0-9]", "", str(event_short_name or "STAFF"))
        event_part = re.sub(r"^STAFF", "", event_part, flags=re.IGNORECASE).upper() or "STAFF"
        if not college_part:
            raise ValueError("College code is required for staff chest-number generation.")
        return f"{college_part}-{event_part}-{secrets.choice(available)}"

    def issue_chest_number(self, assignment_id: int) -> dict[str, Any]:
        """Issue a unique chest number to approved participating faculty."""
        self.connection.execute("SAVEPOINT issue_staff_chest")
        try:
            row = self.connection.execute(
                """SELECT a.id AS assignment_id, a.staff_id, a.staff_event_id,
                          a.competition_level_id, s.college_id, s.approval_status,
                          s.is_active, s.staff_category, c.college_code,
                          e.chest_short_code, e.event_code, e.event_name
                   FROM staff_event_assignments a
                   JOIN staff_members s ON s.id=a.staff_id
                   JOIN colleges c ON c.id=s.college_id
                   JOIN staff_events e ON e.id=a.staff_event_id
                   WHERE a.id=? AND s.is_active=1 AND c.is_active=1 AND e.is_active=1""",
                (int(assignment_id),),
            ).fetchone()
            if row is None:
                raise ValueError("Active staff event assignment not found.")
            if row["approval_status"] != "APPROVED":
                raise ValueError("Staff approval is required before issuing a chest number.")
            if row["staff_category"] != "PARTICIPATING_FACULTY":
                raise ValueError("Only participating faculty can receive event chest numbers.")
            existing = self.connection.execute(
                "SELECT chest_number FROM staff_event_chest_numbers WHERE assignment_id=?",
                (int(assignment_id),),
            ).fetchone()
            if existing:
                self.connection.execute("RELEASE SAVEPOINT issue_staff_chest")
                return {"assignment_id": int(assignment_id), "chest_number": existing["chest_number"]}
            level = self.connection.execute(
                "SELECT code FROM competition_levels WHERE id=?",
                (int(row["competition_level_id"]),),
            ).fetchone()
            level_code = str(level["code"]).upper()
            required = self.connection.execute(
                "SELECT amount_paise FROM fee_rules WHERE charge_code='FACULTY_EVENT'"
            ).fetchone()
            marker = f"PERSON_PAYMENT|STAFF|{int(row['staff_id'])}|{level_code}"
            paid = int(self.connection.execute(
                """SELECT COALESCE(SUM(amount_paise),0) FROM payment_records
                   WHERE is_voided=0 AND college_id=? AND charge_code='FACULTY_EVENT'
                     AND level_code=? AND notes=?""",
                (int(row["college_id"]), level_code, marker),
            ).fetchone()[0])
            required_amount = int(required["amount_paise"]) if required else 0
            if required is None or paid < required_amount:
                raise ValueError(
                    f"Full participating-faculty fee must be paid once for this staff member "
                    f"at {level_code.title()} level (₹{required_amount / 100:,.2f} required, "
                    f"₹{paid / 100:,.2f} paid)."
                )
            chest = self._next_staff_chest_number(
                row["college_code"], _chest_event_short_name(row["event_name"], row["chest_short_code"], row["event_code"]),
                int(row["college_id"]), int(row["staff_event_id"]),
                int(row["competition_level_id"]),
            )
            self.connection.execute(
                """INSERT INTO staff_event_chest_numbers
                   (assignment_id,college_id,staff_event_id,competition_level_id,chest_number)
                   VALUES (?,?,?,?,?)""",
                (int(assignment_id), int(row["college_id"]), int(row["staff_event_id"]),
                 int(row["competition_level_id"]), chest),
            )
            self.connection.execute("RELEASE SAVEPOINT issue_staff_chest")
            return {"assignment_id": int(assignment_id), "chest_number": chest}
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT issue_staff_chest")
            self.connection.execute("RELEASE SAVEPOINT issue_staff_chest")
            raise

    def update_staff(self, staff_id: int, *, college_id: int, full_name: str,
                     staff_category=_UNCHANGED, gender: str | None = None,
                     staff_code: str | None = None, designation=_UNCHANGED,
                     mobile=_UNCHANGED) -> bool:
        name = " ".join(str(full_name or "").split())
        category = None if staff_category is _UNCHANGED else str(staff_category or "").strip().upper()
        normalized_gender = str(gender or "").strip().title() or None
        if not name:
            raise ValueError("Staff name is required.")
        if category is not None and category not in {"PARTICIPATING_FACULTY", "OFFICIATING"}:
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
               SET college_id=?, staff_code=?, full_name=?, gender=?,
                   designation=CASE WHEN ? THEN designation ELSE ? END,
                   mobile=CASE WHEN ? THEN mobile ELSE ? END,
                   staff_category=COALESCE(?, staff_category), updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND is_active=1""",
            (college_id, staff_code, name, normalized_gender,
             designation is _UNCHANGED, None if designation is _UNCHANGED else designation,
             mobile is _UNCHANGED, None if mobile is _UNCHANGED else mobile,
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
