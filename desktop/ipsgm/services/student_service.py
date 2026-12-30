from __future__ import annotations

import json
import sqlite3
from datetime import date
from typing import Any

from ipsgm.database.record_deletion import delete_record_tree
from ipsgm.repositories.participant_assignment_repository import ParticipantAssignmentRepository
from ipsgm.repositories.student_repository import StudentRepository
from ipsgm.services.participant_eligibility_service import ParticipantEligibilityService, _date_of_birth


def student_age_check(value: Any, *, optional: bool = False, today: date | None = None) -> tuple[int | None, str]:
    """Return completed years and any age-related approval blocker."""
    try:
        dob = _date_of_birth(value)
    except ValueError as exc:
        return None, str(exc)
    if dob is None:
        if optional:
            return None, ""
        return None, "Date of birth is required before this student can be approved."
    today = today or date.today()
    if dob > today:
        return None, "Date of birth cannot be in the future."
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    if age > 21:
        return age, f"Student is {age} years old. Only students aged 21 or below can be approved."
    return age, ""


class StudentService:
    """Coordinates imported participant records and eligibility history."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        eligibility: ParticipantEligibilityService | None = None,
    ):
        self.connection = connection
        self.students = StudentRepository(connection)
        self.assignments = ParticipantAssignmentRepository(connection)
        self.eligibility = eligibility or ParticipantEligibilityService()

    def _competition_level_id(self, level: str) -> int:
        row = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code = ?", (level,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Competition level is not configured: {level.title()}.")
        return int(row["id"])

    @staticmethod
    def _eligibility_student(student: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        payload = dict(student)
        for field in (
            "regular_student",
            "industrial_training",
            "industrial_training_in_academic_schedule",
        ):
            if payload.get(field) is not None:
                payload[field] = bool(payload[field])
        return payload

    @staticmethod
    def _bool_or_none(value: Any) -> int | None:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            return int(value)
        normalized = str(value).strip().casefold()
        if normalized in {"1", "yes", "true", "y"}:
            return 1
        if normalized in {"0", "no", "false", "n"}:
            return 0
        raise ValueError(f"Expected yes/no value, received: {value}")

    def create_student(self, data: dict[str, Any]) -> int:
        required = ("college_id", "pin_number", "participant_name")
        missing = [key for key in required if data.get(key) in (None, "")]
        if missing:
            raise ValueError("Missing required student fields: " + ", ".join(missing))
        gender_value = str(data.get("gender") or "").strip().casefold()
        gender_aliases = {
            "m": "Male", "male": "Male", "boy": "Male",
            "f": "Female", "female": "Female", "girl": "Female",
            "other": "Other",
        }
        gender = gender_aliases.get(gender_value)
        if gender_value and gender is None:
            raise ValueError("Gender must be Male, Female or Other.")
        training_value = (
            self._bool_or_none(data.get("industrial_training"))
            if "industrial_training" in data else 0
        )
        regular_value = (
            self._bool_or_none(data.get("regular_student"))
            if "regular_student" in data
            else (0 if training_value == 1 else 1)
        )
        schedule_value = (
            self._bool_or_none(data.get("industrial_training_in_academic_schedule"))
            if "industrial_training_in_academic_schedule" in data else 0
        )
        payload = {
            "college_id": int(data["college_id"]),
            "pin_number": str(data["pin_number"]).strip().upper(),
            "participant_name": " ".join(str(data["participant_name"]).split()),
            "gender": gender,
            "date_of_birth": self._dob(data.get("date_of_birth")),
            **self._study_fields(data),
            "mobile": data.get("mobile") or None,
            "regular_student": regular_value,
            "industrial_training": training_value,
            "industrial_training_in_academic_schedule": schedule_value,
            "source_import_batch": data.get("source_import_batch") or None,
        }
        try:
            return self.students.create(payload)
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed: students.college_id, students.pin_number" in str(exc):
                raise ValueError("This PIN already exists for the selected college.") from exc
            raise

    def evaluate_eligibility(self, student_id: int, competition_level: str) -> dict[str, Any]:
        level = competition_level.strip().upper()
        if level not in {"REGIONAL", "STATE"}:
            raise ValueError("Competition level must be Regional or State.")
        student = self.students.get(student_id)
        if student is None:
            raise ValueError("Student not found.")
        level_id = self._competition_level_id(level)

        # Imported workbook choices are the intended event entries. Previously
        # approval only evaluated already-created assignments, so imported
        # choices never participated in the college/event capacity check.
        assignments = [
            dict(row) for row in self.assignments.list_for_student(student_id, level_id)
        ]
        preferences = self.connection.execute(
            """SELECT DISTINCT e.id AS event_id, e.event_code, e.event_name,
                      e.sport_type, e.event_type, e.gender_category,
                      ? AS competition_level
               FROM participant_event_preferences p
               JOIN events e ON e.id=p.event_id
               WHERE p.student_id=?
                 AND p.match_status IN ('MATCHED','ASSIGNED')
                 AND e.is_active=1
               ORDER BY e.event_name COLLATE NOCASE""",
            (level.title(), student_id),
        ).fetchall()
        proposed_by_event = {int(row["event_id"]): row for row in preferences}
        for row in assignments:
            proposed_by_event[int(row["event_id"])] = row
        # Convert sqlite3.Row objects before downstream rules use mapping .get().
        proposed_events = [dict(row) for row in proposed_by_event.values()]
        unmatched_count = int(self.connection.execute(
            """SELECT COUNT(*) FROM participant_event_preferences
               WHERE student_id=? AND match_status='UNMATCHED'""",
            (student_id,),
        ).fetchone()[0])

        # Count already-approved students from both imported choices and
        # manually assigned events. UNION prevents one student being counted
        # twice for the same event when both records exist.
        selected_rows = self.connection.execute(
            """SELECT selected.event_id, COUNT(DISTINCT selected.student_id) AS approved_count,
                      COALESCE(l.max_on_field + l.max_substitutes, 0) AS capacity
               FROM (
                   SELECT a.student_id, a.event_id
                   FROM event_assignments a
                   WHERE a.is_active=1 AND a.competition_level_id=?
                   UNION
                   SELECT p.student_id, p.event_id
                   FROM participant_event_preferences p
                   WHERE p.match_status IN ('MATCHED','ASSIGNED')
                     AND p.event_id IS NOT NULL
               ) selected
               JOIN students s ON s.id=selected.student_id
               LEFT JOIN event_participation_limits l ON l.event_id=selected.event_id
               WHERE s.college_id=? AND s.gender=? AND s.is_active=1
                 AND s.approval_status='APPROVED'
                 AND selected.student_id!=?
                 AND selected.event_id IN (
                     SELECT event_id FROM participant_event_preferences
                     WHERE student_id=? AND match_status IN ('MATCHED','ASSIGNED')
                     UNION
                     SELECT event_id FROM event_assignments
                     WHERE student_id=? AND competition_level_id=? AND is_active=1
                 )
               GROUP BY selected.event_id, l.max_on_field, l.max_substitutes""",
            (level_id, int(student["college_id"]), student["gender"], student_id,
             student_id, student_id, level_id),
        ).fetchall()
        approved_counts = {
            int(row["event_id"]): int(row["approved_count"])
            for row in selected_rows
        }
        college_counts = {}
        for event in proposed_events:
            event_id = int(event["event_id"])
            limit = self.connection.execute(
                """SELECT max_on_field + max_substitutes AS capacity
                   FROM event_participation_limits WHERE event_id=?""",
                (event_id,),
            ).fetchone()
            if limit is not None:
                # Include the candidate being evaluated. The candidate is not
                # yet approved, so the query above deliberately excludes them.
                college_counts[event_id] = {
                    "assigned": approved_counts.get(event_id, 0) + 1,
                    "capacity": int(limit["capacity"]),
                    "event_name": event.get("event_name"),
                }

        result = self.eligibility.evaluate(
            self._eligibility_student(student),
            level.title(),
            proposed_events=proposed_events,
            college_event_counts=college_counts,
        )
        # The circular also defines aggregate athletics entries per college:
        # Boys 22 individual + 8 relay; Girls 18 individual + 4 relay.
        athletics_groups = {"INDIVIDUAL": 0, "RELAY": 0}
        for event in proposed_events:
            if str(event.get("sport_type") or "").casefold() != "athletics":
                continue
            code = str(event.get("event_code") or "").casefold()
            group = "RELAY" if code.endswith(("100x4", "400x4")) else "INDIVIDUAL"
            athletics_groups[group] += 1
        for group, candidate_entries in athletics_groups.items():
            if not candidate_entries:
                continue
            limit_row = self.connection.execute(
                """SELECT max_total FROM college_category_limits
                   WHERE sport_type='athletics' AND gender_category=? AND event_group=?""",
                (student["gender"], group),
            ).fetchone()
            if limit_row is None:
                continue
            approved_other_entries = self.connection.execute(
                """SELECT COUNT(*) FROM (
                       SELECT a.student_id, a.event_id
                       FROM event_assignments a
                       WHERE a.is_active=1 AND a.competition_level_id=?
                       UNION
                       SELECT p.student_id, p.event_id
                       FROM participant_event_preferences p
                       WHERE p.match_status IN ('MATCHED','ASSIGNED')
                         AND p.event_id IS NOT NULL
                   ) selected
                   JOIN students s ON s.id=selected.student_id
                   JOIN events e ON e.id=selected.event_id
                   WHERE s.college_id=? AND s.gender=? AND s.is_active=1
                     AND s.approval_status='APPROVED' AND s.id!=?
                     AND e.sport_type='athletics'
                     AND CASE WHEN lower(e.event_code) LIKE '%100x4'
                                   OR lower(e.event_code) LIKE '%400x4'
                              THEN 'RELAY' ELSE 'INDIVIDUAL' END=?""",
                (level_id, int(student["college_id"]), student["gender"], student_id, group),
            ).fetchone()[0]
            total = int(approved_other_entries) + candidate_entries
            if total > int(limit_row["max_total"]):
                result["errors"].append(
                    f"College athletics {group.lower()} limit exceeded: "
                    f"{total}/{int(limit_row['max_total'])} event entries."
                )
        if unmatched_count:
            result["reviews"].append(
                f"{unmatched_count} imported event choice(s) could not be matched to official events."
            )
        if result["errors"]:
            result["status"] = "INELIGIBLE"
        elif result["reviews"]:
            result["status"] = "NEEDS_REVIEW"

        self.connection.execute(
            """INSERT INTO eligibility_checks
               (student_id, competition_level_id, status, rule_version, reference_date, details_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                student_id, level_id, result["status"], result["rule_version"],
                result["reference_date"], json.dumps(result, ensure_ascii=False),
            ),
        )
        return result

    @staticmethod
    def _study_fields(data, existing=None):
        fields = {}
        for key in ("branch_department", "year_of_study"):
            value = data.get(key, existing[key] if existing else None)
            fields[key] = str(value or "").strip() or None
        # Preserve older combined values unless the separate fields actually changed.
        combined = data.get("year_or_branch") or (existing["year_or_branch"] if existing else None)
        if any(value != (existing[key] if existing else None) for key, value in fields.items()):
            combined = " · ".join(filter(None, fields.values())) or None
        return dict(fields, year_or_branch=combined)

    @staticmethod
    def _dob(value):
        parsed = _date_of_birth(value)
        return parsed.isoformat() if parsed else None

    def update_student(self, student_id: int, data: dict[str, Any]) -> bool:
        required = ("participant_name",)
        if any(data.get(key) in (None, "") for key in required):
            raise ValueError("Participant name is required.")
        gender_value = str(data.get("gender") or "").strip().casefold()
        gender_aliases = {
            "m": "Male", "male": "Male", "boy": "Male",
            "f": "Female", "female": "Female", "girl": "Female",
            "other": "Other",
        }
        gender = gender_aliases.get(gender_value)
        if gender_value and gender is None:
            raise ValueError("Gender must be Male, Female or Other.")
        existing = self.students.get(student_id)
        if existing is None or not existing["is_active"]:
            raise ValueError("Active student record not found.")
        pin = str(data.get("pin_number", existing["pin_number"]) or "").strip().upper()
        if not pin:
            raise ValueError("PIN is required.")
        payload = {
            "pin_number": pin,
            "participant_name": " ".join(str(data["participant_name"]).split()),
            "gender": gender if "gender" in data else existing["gender"] or "Male",
            "date_of_birth": self._dob(data["date_of_birth"]) if "date_of_birth" in data else existing["date_of_birth"],
            **self._study_fields(data, existing),
            "mobile": data.get("mobile", existing["mobile"]) or None,
            "regular_student": self._bool_or_none(
                data.get("regular_student") if data.get("regular_student") not in (None, "")
                else existing["regular_student"]
            ),
            "industrial_training": self._bool_or_none(
                data.get("industrial_training") if data.get("industrial_training") not in (None, "")
                else existing["industrial_training"]
            ),
            "industrial_training_in_academic_schedule": self._bool_or_none(
                data.get("industrial_training_in_academic_schedule")
                if data.get("industrial_training_in_academic_schedule") not in (None, "")
                else existing["industrial_training_in_academic_schedule"]
            ),
        }
        try:
            updated = self.students.update(student_id, payload)
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed: students.college_id, students.pin_number" in str(exc):
                raise ValueError("This PIN already exists for the selected college.") from exc
            raise
        if not updated:
            raise ValueError("Active student record not found.")
        return True

    def approve_student(self, student_id: int, competition_level: str = "Regional") -> bool:
        level = str(competition_level or "").strip().upper()
        if level not in {"REGIONAL", "STATE"}:
            raise ValueError("Competition level must be Regional or State.")
        level_id = self._competition_level_id(level)
        has_event = self.connection.execute(
            """SELECT EXISTS (
                   SELECT 1 FROM event_assignments a
                   JOIN events e ON e.id=a.event_id
                   WHERE a.student_id=? AND a.competition_level_id=?
                     AND a.is_active=1 AND e.is_active=1
                   UNION ALL
                   SELECT 1 FROM participant_event_preferences p
                   JOIN events e ON e.id=p.event_id
                   WHERE p.student_id=? AND p.event_id IS NOT NULL
                     AND p.match_status IN ('MATCHED', 'ASSIGNED')
                     AND e.is_active=1
               )""",
            (int(student_id), level_id, int(student_id)),
        ).fetchone()[0]
        if not has_event:
            raise ValueError(
                "At least one valid event must be selected before this student can be approved."
            )
        student = self.students.get(int(student_id))
        if student is None or not student["is_active"]:
            raise ValueError("Active student record not found.")
        _, issue = student_age_check(student["date_of_birth"], optional=student["dob_optional"])
        if issue:
            raise ValueError(issue)

        result = self.evaluate_eligibility(student_id, competition_level)
        if result["status"] != "ELIGIBLE":
            reasons = result.get("errors", []) + result.get("reviews", [])
            explanation = "; ".join(reasons[:3]) or result["status"]
            raise ValueError(
                f"This student is {result['status'].replace('_', ' ').lower()} and cannot be approved. "
                + explanation
            )
        if not self.students.set_approval_status(student_id, "APPROVED"):
            raise ValueError("Active student record not found.")
        return True

    def reject_student(self, student_id: int) -> bool:
        if not self.students.set_approval_status(student_id, "REJECTED"):
            raise ValueError("Active student record not found.")
        return True

    def delete_student(self, student_id: int) -> bool:
        if not delete_record_tree(self.connection, "students", "id", int(student_id)):
            raise ValueError("Student record not found.")
        return True
