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
        chest_number = student["chest_number"]
        try:
            assignment_id = self.assignments.create(student_id, event_id, level_id)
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

    def allocate_chest_numbers(self, student_ids: list[int]) -> list[dict[str, Any]]:
        """Assign one competition-wide random integer to each selected student."""
        ids = list(dict.fromkeys(int(value) for value in student_ids))
        if not ids:
            return []
        self.connection.execute("SAVEPOINT allocate_global_chest_numbers")
        try:
            participants = self.connection.execute(
                """SELECT DISTINCT s.id, s.chest_number, s.approval_status
                   FROM students s
                   WHERE s.is_active=1
                     AND (
                         EXISTS (
                             SELECT 1
                             FROM event_assignments a
                             JOIN events e ON e.id=a.event_id
                             WHERE a.student_id=s.id AND a.is_active=1
                               AND e.is_active=1 AND lower(e.sport_type)='athletics'
                         )
                         OR EXISTS (
                             SELECT 1
                             FROM participant_event_preferences p
                             JOIN events e ON e.id=p.event_id
                             WHERE p.student_id=s.id
                               AND p.match_status IN ('MATCHED', 'ASSIGNED')
                               AND e.is_active=1 AND lower(e.sport_type)='athletics'
                         )
                     )
                   ORDER BY s.id"""
            ).fetchall()
            total = len(participants)
            by_id = {int(row["id"]): row for row in participants}
            selected = []
            for sid in ids:
                row = by_id.get(sid)
                if row is None:
                    raise ValueError(f"Student {sid} has no active athletics participation.")
                if str(row["approval_status"] or "PENDING").strip().upper() != "APPROVED":
                    raise ValueError(f"Student {sid} must be approved before chest-number allocation.")
                if row["chest_number"] is None:
                    student = self.students.get(sid)
                    paid_any = False
                    for level in ("REGIONAL", "STATE"):
                        required = self.connection.execute(
                            "SELECT amount_paise FROM fee_rules WHERE charge_code=?",
                            (f"STUDENT_{level}",),
                        ).fetchone()
                        if required is None:
                            continue
                        marker = f"PERSON_PAYMENT|STUDENT|{sid}|{level}"
                        paid = self.connection.execute(
                            """SELECT COALESCE(SUM(amount_paise),0) AS total
                               FROM payment_records
                               WHERE college_id=? AND charge_code=? AND level_code=? AND notes=?""",
                            (int(student["college_id"]), f"STUDENT_{level}", level, marker),
                        ).fetchone()
                        if int(paid["total"]) >= int(required["amount_paise"]):
                            paid_any = True
                            break
                    if not paid_any:
                        raise ValueError(f"Student {sid} must have a fully paid Regional or State participation fee.")
                    selected.append(sid)
            if not selected:
                result = [{"student_id": sid, "chest_number": int(by_id[sid]["chest_number"])} for sid in ids]
                self.connection.execute("RELEASE SAVEPOINT allocate_global_chest_numbers")
                return result
            used = {int(row["chest_number"]) for row in participants if row["chest_number"] is not None}
            upper = max(total, max(used, default=0) + len(selected))
            available = [n for n in range(1, upper + 1) if n not in used]
            chosen = secrets.SystemRandom().sample(available, len(selected))
            for sid, number in zip(selected, chosen):
                cursor = self.connection.execute(
                    "UPDATE students SET chest_number=?, updated_at=CURRENT_TIMESTAMP WHERE id=? AND is_active=1 AND approval_status='APPROVED' AND chest_number IS NULL",
                    (number, sid))
                if cursor.rowcount != 1:
                    raise ValueError(f"Chest number allocation conflict for student {sid}.")
            result = [{"student_id": sid, "chest_number": int(
                self.connection.execute("SELECT chest_number FROM students WHERE id=?", (sid,)).fetchone()["chest_number"]
            )} for sid in ids]
            self.connection.execute("RELEASE SAVEPOINT allocate_global_chest_numbers")
            return result
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT allocate_global_chest_numbers")
            self.connection.execute("RELEASE SAVEPOINT allocate_global_chest_numbers")
            raise

    def issue_chest_number(self, assignment_id: int) -> dict[str, Any]:
        """Compatibility wrapper: allocate the student's global number."""
        row = self.connection.execute(
            "SELECT student_id FROM event_assignments WHERE id=? AND is_active=1", (int(assignment_id),)
        ).fetchone()
        if row is None:
            raise ValueError("Active participant assignment not found.")
        result = self.allocate_chest_numbers([int(row["student_id"])])[0]
        return {"assignment_id": int(assignment_id), "chest_number": result["chest_number"]}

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
