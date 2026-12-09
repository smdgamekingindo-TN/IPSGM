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


import re
import secrets
import sqlite3
from typing import Any

from ipsgm.repositories.participant_assignment_repository import ParticipantAssignmentRepository
from ipsgm.repositories.student_repository import StudentRepository
from ipsgm.services.participant_eligibility_service import ParticipantEligibilityService


class ParticipantAssignmentService:
    """Assigns college-imported participants to events under operator control."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        eligibility: ParticipantEligibilityService | None = None,
    ):
        self.connection = connection
        self.students = StudentRepository(connection)
        self.assignments = ParticipantAssignmentRepository(connection)
        self.eligibility = eligibility or ParticipantEligibilityService()

    def _level_id(self, level: str) -> int:
        code = str(level or "").strip().upper()
        if code not in {"REGIONAL", "STATE"}:
            raise ValueError("Competition level must be Regional or State.")
        row = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code=?", (code,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Competition level is not configured: {code.title()}.")
        return int(row["id"])

    @staticmethod
    def _eligibility_student(student: sqlite3.Row) -> dict[str, Any]:
        result = dict(student)
        for field in ("regular_student", "industrial_training", "industrial_training_in_academic_schedule"):
            if result.get(field) is not None:
                result[field] = bool(result[field])
        return result

    def _next_chest_number(
        self, college_code: str, event_short_name: str,
        college_id: int, event_id: int, level_id: int,
    ) -> str:
        # Keep the serial random, but display the full official identifier:
        # COLLEGECODE-EVENTSHORTNAME-01 (01 through 29).
        used = {
            str(row["chest_number"]).rsplit("-", 1)[-1]
            for row in self.connection.execute(
                "SELECT chest_number FROM event_chest_numbers WHERE college_id=? AND event_id=? AND competition_level_id=?",
                (college_id, event_id, level_id),
            ).fetchall()
        }
        available = [f"{number:02d}" for number in range(1, 30) if f"{number:02d}" not in used]
        if not available:
            raise ValueError("All chest numbers 01–29 are already allocated for this college, event and level.")
        college_part = re.sub(r"[^A-Za-z0-9]", "", str(college_code)).upper()
        event_part = re.sub(r"[^A-Za-z0-9]", "", str(event_short_name)).upper()
        if not college_part or not event_part:
            raise ValueError("College code and event short name are required for chest-number generation.")
        return f"{college_part}-{event_part}-{secrets.choice(available)}"

    def assign(
        self, *, student_id: int, event_id: int, competition_level: str
    ) -> dict[str, Any]:
        # Acquire SQLite's write reservation before reading capacity or generating
        # a chest number. Locking the college serializes competing assignments
        # from different students at the same college.
        self.connection.execute("SAVEPOINT participant_assignment")
        try:
            self.connection.execute(
                """UPDATE colleges SET updated_at=updated_at
                   WHERE id=(SELECT college_id FROM students WHERE id=?)""",
                (student_id,),
            )
            result = self._assign_locked(
                student_id=student_id,
                event_id=event_id,
                competition_level=competition_level,
            )
            self.connection.execute("RELEASE SAVEPOINT participant_assignment")
            return result
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT participant_assignment")
            self.connection.execute("RELEASE SAVEPOINT participant_assignment")
            raise

    def _assign_locked(
        self, *, student_id: int, event_id: int, competition_level: str
    ) -> dict[str, Any]:
        student = self.students.get(student_id)
        if student is None or not student["is_active"]:
            raise ValueError("Active participant not found. Import the college data or reactivate the participant.")
        if student["approval_status"] != "APPROVED":
            raise ValueError("Student approval is required before assigning an event or chest number.")
        level_code = str(competition_level or "").strip().upper()
        paid_marker = f"PERSON_PAYMENT|STUDENT|{int(student_id)}|{level_code}"
        payment = self.connection.execute(
            """SELECT COALESCE(SUM(amount_paise), 0) AS paid_paise
               FROM payment_records
               WHERE college_id=? AND charge_code=? AND level_code=? AND notes=?""",
            (int(student["college_id"]), f"STUDENT_{level_code}", level_code, paid_marker),
        ).fetchone()
        required_fee = self.connection.execute(
            "SELECT amount_paise FROM fee_rules WHERE charge_code=?",
            (f"STUDENT_{level_code}",),
        ).fetchone()
        if required_fee is None or int(payment["paid_paise"]) < int(required_fee["amount_paise"]):
            raise ValueError("Full student participation fee must be paid in the Money Calculator before a chest number can be issued.")
        event = self.connection.execute(
            "SELECT * FROM events WHERE id=? AND is_active=1", (event_id,)
        ).fetchone()
        if event is None:
            raise ValueError("Active event not found.")
        if event["gender_category"] in {"Male", "Female"} and student["gender"] != event["gender_category"]:
            raise ValueError("Participant gender does not match this event category.")

        level_id = self._level_id(competition_level)
        if str(competition_level).strip().upper() == "STATE":
            regional_level = self.connection.execute(
                "SELECT id FROM competition_levels WHERE code='REGIONAL'"
            ).fetchone()
            qualification = self.connection.execute(
                """SELECT rr.place
                   FROM event_result_entries rr
                   JOIN event_assignments regional_assignment
                     ON regional_assignment.id=rr.assignment_id
                   JOIN students regional_student
                     ON regional_student.id=regional_assignment.student_id
                   WHERE regional_assignment.student_id=?
                     AND regional_assignment.event_id=?
                     AND regional_assignment.competition_level_id=?
                     AND regional_assignment.is_active=1
                     AND regional_student.is_active=1
                     AND rr.placement_confirmed=1
                   ORDER BY rr.place LIMIT 1""",
                (student_id, event_id, int(regional_level["id"])),
            ).fetchone()
            required_places = (1, 2) if event["sport_type"] == "athletics" else (1,)
            if qualification is None or int(qualification["place"]) not in required_places:
                allowed = "1st or 2nd place in athletics" if event["sport_type"] == "athletics" else "1st place in Games"
                raise ValueError(
                    f"State assignment requires this same participant to qualify in the same Regional event ({allowed})."
                )
        current = [
            dict(row) for row in self.assignments.list_for_student(student_id, level_id)
        ]
        if any(int(row["event_id"]) == event_id for row in current):
            raise ValueError("This participant is already assigned to that event at this competition level.")
        proposed = dict(event)
        proposed["event_id"] = event_id
        proposed["competition_level"] = competition_level.title()
        evaluation = self.eligibility.evaluate(
            self._eligibility_student(student),
            competition_level.title(),
            proposed_events=current + [proposed],
        )
        if evaluation["status"] == "INELIGIBLE":
            raise ValueError("Assignment blocked by eligibility rules: " + "; ".join(evaluation["errors"]))

        college = self.connection.execute(
            "SELECT college_code FROM colleges WHERE id=?", (student["college_id"],)
        ).fetchone()
        event_limit = self.connection.execute(
            "SELECT max_on_field, max_substitutes FROM event_participation_limits WHERE event_id=?",
            (event_id,),
        ).fetchone()
        if event_limit is not None:
            assigned_count = self.connection.execute(
                """SELECT COUNT(*) FROM event_assignments a
                   JOIN students s ON s.id=a.student_id
                   WHERE s.college_id=? AND s.gender=? AND s.is_active=1
                     AND a.event_id=? AND a.competition_level_id=? AND a.is_active=1""",
                (student["college_id"], student["gender"], event_id, level_id),
            ).fetchone()[0]
            event_capacity = int(event_limit["max_on_field"]) + int(event_limit["max_substitutes"])
            if assigned_count >= event_capacity:
                raise ValueError(
                    f"College event limit reached for {event['event_name']} "
                    f"({assigned_count}/{event_capacity} participants including substitutes)."
                )
        if event["sport_type"] == "athletics":
            event_group = (
                "RELAY" if event["event_code"].endswith(("100x4", "400x4"))
                else "INDIVIDUAL"
            )
            category_limit = self.connection.execute(
                """SELECT max_total FROM college_category_limits
                   WHERE sport_type='athletics' AND gender_category=? AND event_group=?""",
                (student["gender"], event_group),
            ).fetchone()
            if category_limit is not None:
                total_athletics = self.connection.execute(
                    """SELECT COUNT(*) FROM event_assignments a
                       JOIN students s ON s.id=a.student_id
                       JOIN events e ON e.id=a.event_id
                       WHERE s.college_id=? AND s.gender=? AND s.is_active=1
                         AND a.competition_level_id=? AND a.is_active=1
                         AND e.sport_type='athletics'
                         AND CASE
                           WHEN e.event_code LIKE '%100x4' OR e.event_code LIKE '%400x4'
                           THEN 'RELAY' ELSE 'INDIVIDUAL' END = ?""",
                    (student["college_id"], student["gender"], level_id, event_group),
                ).fetchone()[0]
                if total_athletics >= int(category_limit["max_total"]):
                    raise ValueError(
                        f"College {student['gender'].lower()} athletics {event_group.lower()} "
                        f"limit reached ({total_athletics}/{category_limit['max_total']} event entries)."
                    )
        chest_number = self._next_chest_number(
            college["college_code"],
            _chest_event_short_name(event["event_name"], event["chest_short_code"], event["event_code"]),
            int(student["college_id"]), event_id, level_id,
        )
        try:
            assignment_id = self.assignments.create(student_id, event_id, level_id, chest_number)
        except sqlite3.IntegrityError as exc:
            if "uq_active_participant_event_level" in str(exc) or "UNIQUE constraint failed: event_assignments.student_id" in str(exc):
                raise ValueError("This participant is already assigned to that event at this competition level.") from exc
            raise
        self.connection.execute(
            """UPDATE participant_event_preferences
               SET match_status='ASSIGNED'
               WHERE student_id=? AND event_id=? AND match_status='MATCHED'""",
            (student_id, event_id),
        )
        return {
            "assignment_id": assignment_id,
            "chest_number": chest_number,
            "eligibility": evaluation,
        }

    def issue_chest_number(self, assignment_id: int) -> dict[str, Any]:
        """Issue a chest number for an existing approved and fully paid assignment."""
        self.connection.execute("SAVEPOINT issue_chest_number")
        try:
            row = self.connection.execute(
                """SELECT a.id, a.student_id, a.event_id, a.competition_level_id,
                          s.college_id, s.approval_status, s.is_active,
                          c.college_code, e.chest_short_code, e.event_code,
                          cn.chest_number
                   FROM event_assignments a
                   JOIN students s ON s.id=a.student_id
                   JOIN colleges c ON c.id=s.college_id
                   JOIN events e ON e.id=a.event_id
                   LEFT JOIN event_chest_numbers cn ON cn.assignment_id=a.id
                   WHERE a.id=? AND a.is_active=1""",
                (int(assignment_id),),
            ).fetchone()
            if row is None or not row["is_active"]:
                raise ValueError("Active participant assignment not found.")
            if row["approval_status"] != "APPROVED":
                raise ValueError("Student approval is required before issuing a chest number.")
            level_row = self.connection.execute(
                "SELECT code FROM competition_levels WHERE id=?",
                (row["competition_level_id"],),
            ).fetchone()
            level_code = str(level_row["code"]).upper()
            marker = f"PERSON_PAYMENT|STUDENT|{int(row['student_id'])}|{level_code}"
            paid = self.connection.execute(
                """SELECT COALESCE(SUM(amount_paise), 0) AS paid_paise
                   FROM payment_records
                   WHERE college_id=? AND charge_code=? AND level_code=? AND notes=?""",
                (int(row["college_id"]), f"STUDENT_{level_code}", level_code, marker),
            ).fetchone()
            required_fee = self.connection.execute(
                "SELECT amount_paise FROM fee_rules WHERE charge_code=?",
                (f"STUDENT_{level_code}",),
            ).fetchone()
            if required_fee is None or int(paid["paid_paise"]) < int(required_fee["amount_paise"]):
                raise ValueError("Full student participation fee must be paid before a chest number can be issued.")
            if row["chest_number"]:
                self.connection.execute("RELEASE SAVEPOINT issue_chest_number")
                return {"assignment_id": int(assignment_id), "chest_number": row["chest_number"]}
            chest = self._next_chest_number(
                row["college_code"], row["chest_short_code"] or row["event_code"],
                int(row["college_id"]), int(row["event_id"]), int(row["competition_level_id"]),
            )
            self.connection.execute(
                """INSERT INTO event_chest_numbers
                   (assignment_id, college_id, event_id, competition_level_id, chest_number)
                   VALUES (?, ?, ?, ?, ?)""",
                (int(assignment_id), int(row["college_id"]), int(row["event_id"]),
                 int(row["competition_level_id"]), chest),
            )
            self.connection.execute("RELEASE SAVEPOINT issue_chest_number")
            return {"assignment_id": int(assignment_id), "chest_number": chest}
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT issue_chest_number")
            self.connection.execute("RELEASE SAVEPOINT issue_chest_number")
            raise

    def list_assignments(
        self,
        *,
        college_id: int | None = None,
        event_id: int | None = None,
        competition_level: str | None = None,
        search: str = "",
    ) -> list[sqlite3.Row]:
        level_id = self._level_id(competition_level) if competition_level else None
        return self.assignments.list_assignments(
            college_id=college_id,
            event_id=event_id,
            level_id=level_id,
            search=search,
        )

    def unassign(self, assignment_id: int) -> bool:
        if not self.assignments.unassign(assignment_id):
            raise ValueError("Active event assignment not found.")
        return True
