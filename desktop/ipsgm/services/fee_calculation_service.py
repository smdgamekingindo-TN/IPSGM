from __future__ import annotations

import sqlite3
from collections.abc import Mapping


class FeeCalculationService:
    """Calculates college dues from the persisted official fee schedule."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def _fee_rule(self, charge_code: str) -> tuple[int, int]:
        row = self.connection.execute(
            """SELECT amount_paise, minimum_amount_paise
               FROM fee_rules WHERE charge_code=?""",
            (charge_code,),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"Required fee rule is missing: {charge_code}.")
        return int(row["amount_paise"]), int(row["minimum_amount_paise"])

    def eligible_student_ids(self, college_id: int | None, level: str) -> set[int]:
        """Approved students with an active assignment or a matched event preference."""
        level_id = self._level_id(level.upper())
        return {
            row["student_id"] for row in self.connection.execute(
                """SELECT s.id AS student_id
                   FROM students s
                   WHERE (? IS NULL OR s.college_id=?) AND s.is_active=1
                     AND s.approval_status='APPROVED'
                     AND (
                         EXISTS (
                             SELECT 1 FROM event_assignments a
                             JOIN events e ON e.id=a.event_id AND e.is_active=1
                             WHERE a.student_id=s.id
                               AND a.competition_level_id=? AND a.is_active=1
                         )
                         OR EXISTS (
                             SELECT 1 FROM participant_event_preferences p
                             JOIN events e ON e.id=p.event_id AND e.is_active=1
                             WHERE p.student_id=s.id AND p.event_id IS NOT NULL
                               AND p.match_status IN ('MATCHED', 'ASSIGNED')
                         )
                     )""",
                (college_id, college_id, level_id),
            ).fetchall()
        }

    def calculate_college(
        self,
        *,
        college_id: int,
        competition_level: str,
        officiating_faculty_days: Mapping[int, int] | None = None,
    ) -> dict:
        level = str(competition_level or "").strip().upper()
        if level not in {"REGIONAL", "STATE"}:
            raise ValueError("Competition level must be Regional or State.")
        college = self.connection.execute(
            "SELECT id, name, student_strength FROM colleges WHERE id=? AND is_active=1",
            (college_id,),
        ).fetchone()
        if college is None:
            raise ValueError("Active college not found.")
        level_id = self._level_id(level)

        student_rate, _ = self._fee_rule(f"STUDENT_{level}")
        faculty_rate, _ = self._fee_rule("FACULTY_EVENT")
        officiating_rate, _ = self._fee_rule("OFFICIATING_FACULTY_HONORARIUM_DAY")
        institution_rate, institution_minimum = self._fee_rule("INSTITUTION_CONTRIBUTION")

        participant_ids = self.eligible_student_ids(college_id, level)
        faculty_count = int(self.connection.execute(
            """SELECT COUNT(DISTINCT s.id) FROM staff_members s
               WHERE s.college_id=? AND s.is_active=1 AND s.approval_status='APPROVED'
                 AND s.staff_category='PARTICIPATING_FACULTY'
                 AND EXISTS (
                     SELECT 1 FROM staff_event_assignments a
                     WHERE a.staff_id=s.id AND a.competition_level_id=?
                 )""",
            (college_id, level_id),
        ).fetchone()[0])

        lines = []
        student_fee = len(participant_ids) * student_rate
        lines.append(self._line(
            "Student participation fee", len(participant_ids),
            student_rate, student_fee,
            "Charged once per participant per competition level, regardless of event count.",
        ))
        faculty_fee = faculty_count * faculty_rate
        lines.append(self._line(
            "Participating faculty participation fee", faculty_count,
            faculty_rate, faculty_fee,
            "Charged once per approved participating faculty member per competition level, regardless of how many events they enter.",
        ))

        room_bed_days = int(self.connection.execute(
            """SELECT COALESCE(SUM(a.occupied_beds * a.stay_days),0)
               FROM room_allocations a
               WHERE a.participant_college_id=? AND a.competition_level_id=?""",
            (college_id, level_id),
        ).fetchone()[0])

        if college["student_strength"] is None:
            institution_amount = None
            institution_line = {
                "description": "Institution contribution",
                "quantity": None, "unit_amount": self._rupees(institution_rate),
                "amount": None,
                "note": (
                    f"Enter total enrolled student strength; "
                    f"₹{self._rupees(institution_rate):g} per enrolled student, "
                    f"minimum ₹{self._rupees(institution_minimum):g}."
                ),
                "needs_input": True, "level_independent": True,
            }
        else:
            institution_amount = max(
                int(college["student_strength"]) * institution_rate,
                institution_minimum,
            )
            institution_line = self._line(
                "Institution contribution", int(college["student_strength"]),
                institution_rate, institution_amount,
                "Institution-wide one-time contribution; not repeated per competition level.",
            )
            institution_line["minimum_applied"] = institution_amount == institution_minimum
            institution_line["level_independent"] = True
        lines.append(institution_line)

        level_total = student_fee + faculty_fee
        college_total = None if institution_amount is None else level_total + institution_amount

        officiating_days = self._validated_days(officiating_faculty_days or {})
        host_honorarium = officiating_days * officiating_rate
        host_expenses = [self._line(
            "Officiating umpire/referee honorarium", officiating_days,
            officiating_rate, host_honorarium,
            "Paid by the host institution per officiating umpire/referee per day; not a college participation fee.",
        )]

        return {
            "college_id": college_id,
            "college_name": college["name"],
            "competition_level": level.title(),
            "participant_count": len(participant_ids),
            "faculty_count": faculty_count,
            "faculty_event_count": faculty_count,
            "accommodation_bed_days": room_bed_days,
            "accommodation_charge": 0,
            "level_dues": self._rupees(level_total),
            "institution_contribution": self._rupees(institution_amount) if institution_amount is not None else None,
            "total_college_dues": self._rupees(college_total) if college_total is not None else None,
            "complete": institution_amount is not None,
            "lines": lines,
            "host_expenses": host_expenses,
            "host_expense_total": self._rupees(host_honorarium),
            "currency": "INR",
        }

    def _validated_days(self, values: Mapping[int, int]) -> int:
        total = 0
        for person_id, days in values.items():
            try:
                staff_id = int(person_id)
                day_count = int(days)
            except (TypeError, ValueError) as exc:
                raise ValueError("Officiating faculty days must use valid staff IDs and whole days.") from exc
            if staff_id <= 0 or day_count < 0:
                raise ValueError("Officiating faculty days must be non-negative and linked to valid staff IDs.")
            staff = self.connection.execute(
                """SELECT staff_category, is_active FROM staff_members WHERE id=?""",
                (staff_id,),
            ).fetchone()
            if staff is None or not staff["is_active"] or staff["staff_category"] != "OFFICIATING":
                raise ValueError(
                    f"Staff ID {staff_id} is not an active officiating faculty member."
                )
            total += day_count
        return total

    def _level_id(self, code: str) -> int:
        row = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code=?", (code,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Competition level {code.title()} is not configured.")
        return int(row["id"])

    @staticmethod
    def _rupees(paise: int) -> int | float:
        return paise / 100

    @classmethod
    def _line(cls, description: str, quantity: int, unit_paise: int,
              total_paise: int, note: str) -> dict:
        return {
            "description": description,
            "quantity": quantity,
            "unit_amount": cls._rupees(unit_paise),
            "amount": cls._rupees(total_paise),
            "note": note,
        }
