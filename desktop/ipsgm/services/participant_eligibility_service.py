from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import re
from typing import Any, Iterable


@dataclass(frozen=True)
class EligibilityRules:
    current_ipsm_year: int = 2026
    athletics_limits: dict[str, dict[str, int]] = field(default_factory=lambda: {
        "Male": {"track": 3, "field": 3},
        "Female": {"track": 2, "field": 2},
    })
    athletics_total_limits: dict[str, int] = field(default_factory=lambda: {"Male": 5, "Female": 4})
    version: str = "IPSGM-2026-27-guidelines-v7"


def _date_of_birth(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value or "").strip()
    if not raw:
        return None
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, pattern).date()
        except ValueError:
            continue
    raise ValueError("Date of birth must use YYYY-MM-DD, DD/MM/YYYY or DD-MM-YYYY.")


def _pin_admission_year(pin_number: Any) -> int | None:
    match = re.match(r"^(\d{2})", str(pin_number or "").strip())
    return 2000 + int(match.group(1)) if match else None


class ParticipantEligibilityService:
    """Eligibility checks transcribed from the official 2026-27 IPSGM circular."""

    def __init__(self, rules: EligibilityRules | None = None):
        self.rules = rules or EligibilityRules()

    def evaluate(
        self,
        student: dict[str, Any],
        competition_level: str,
        proposed_events: Iterable[dict[str, Any]] = (),
        existing_events: Iterable[dict[str, Any]] = (),
        *,
        college_event_counts: dict[int, dict[str, int]] | None = None,
    ) -> dict[str, Any]:
        errors: list[str] = []
        reviews: list[str] = []
        passed: list[str] = []

        reference_date = date(self.rules.current_ipsm_year, 6, 1)
        try:
            dob = _date_of_birth(student.get("date_of_birth"))
            if dob is None:
                reviews.append("Date of birth is missing; age eligibility needs manual verification.")
            elif dob > reference_date:
                errors.append(
                    f"Date of birth {dob.isoformat()} is after the official reference date {reference_date.isoformat()}."
                )
            else:
                age = reference_date.year - dob.year - (
                    (reference_date.month, reference_date.day) < (dob.month, dob.day)
                )
                if age >= 21:
                    errors.append(
                        f"Age condition failed: student is {age} on {reference_date.isoformat()}; participants must be under 21."
                    )
                else:
                    passed.append(
                        f"Age condition passed: student is {age} on {reference_date.isoformat()} (under 21)."
                    )
        except ValueError as exc:
            errors.append(f"Invalid date of birth: {exc}")

        admission_year = _pin_admission_year(student.get("pin_number"))
        first_year = self.rules.current_ipsm_year - 2
        if admission_year is None:
            errors.append("PIN format is invalid; the first two digits must identify the admission year.")
            study_year = None
        elif admission_year < first_year or admission_year > self.rules.current_ipsm_year:
            errors.append(f"PIN admission year {admission_year} is outside the eligible range {first_year}-{self.rules.current_ipsm_year}.")
            study_year = None
        else:
            study_year = self.rules.current_ipsm_year - admission_year + 1
            passed.append(f"PIN admission year {admission_year} identifies a {study_year}-year student.")

        regular = student.get("regular_student")
        training = student.get("industrial_training")
        in_schedule = student.get("industrial_training_in_academic_schedule")
        if regular is True or (training is True and in_schedule is True):
            passed.append("Student status confirmed: bona fide regular student or eligible academic-schedule industrial trainee.")
        elif regular is False and not (training is True and in_schedule is True):
            errors.append("Student is not confirmed as a bona fide regular student or eligible academic-schedule industrial trainee.")
        else:
            reviews.append("Student status needs confirmation (regular student / industrial training in academic schedule).")

        reviews.append(
            "Participation history needs review: first-/second-/third-year repeat limits "
            "require official interpretation and verified prior-edition records."
        )
        if competition_level.strip().casefold() == "state":
            reviews.append(
                "Regional-to-State qualification needs review because the official qualifying criteria "
                "are not yet configured."
            )

        gender = str(student.get("gender") or "").strip().title()
        level_events = [
            item for item in list(existing_events) + list(proposed_events)
            if str(item.get("competition_level") or competition_level).casefold() == competition_level.casefold()
        ]
        for item in level_events:
            category = str(item.get("gender_category") or "").strip().title()
            if category in {"Male", "Female"} and gender != category:
                errors.append(
                    f"Gender mismatch: {item.get('event_name', 'Selected event')} is for {category} participants, but this student is {gender or 'unspecified'}."
                )

        event_ids: dict[str, int] = {}
        for item in level_events:
            event_id = item.get("event_id", item.get("id"))
            key = str(event_id if event_id is not None else item.get("event_name") or "").strip().casefold()
            if key:
                event_ids[key] = event_ids.get(key, 0) + 1
        duplicates = [key for key, count in event_ids.items() if count > 1]
        if duplicates:
            errors.append("Duplicate event participation detected: " + ", ".join(duplicates) + ".")

        for event_id, counts in (college_event_counts or {}).items():
            assigned = int(counts.get("assigned", 0))
            capacity = int(counts.get("capacity", 0))
            if capacity and assigned > capacity:
                errors.append(
                    f"College event capacity exceeded for event {event_id}: {assigned}/{capacity} participants including substitutes."
                )
            elif capacity:
                passed.append(f"College event capacity for event {event_id}: {assigned}/{capacity}.")

        if gender not in self.rules.athletics_limits:
            if any(str(item.get("sport_type") or "").casefold() == "athletics" for item in level_events):
                reviews.append("Gender/category is missing or outside the configured athletics categories.")
        else:
            athletics = [item for item in level_events if str(item.get("sport_type") or "").casefold() == "athletics"]
            counts = {"track": 0, "field": 0}
            unknown = []
            for item in athletics:
                event_type = str(item.get("event_type") or "").casefold()
                if event_type in counts:
                    counts[event_type] += 1
                else:
                    unknown.append(str(item.get("event_name") or "Unnamed athletics event"))
            for kind, limit in self.rules.athletics_limits[gender].items():
                if counts[kind] > limit:
                    errors.append(f"{gender} athletics limit exceeded: {counts[kind]} {kind} events; maximum is {limit}.")
                else:
                    passed.append(f"{gender} athletics {kind} count is within limit ({counts[kind]}/{limit}).")
            total = sum(counts.values())
            total_limit = self.rules.athletics_total_limits[gender]
            if total > total_limit:
                errors.append(f"{gender} athletics total exceeded: {total}; maximum is {total_limit}.")
            else:
                passed.append(f"{gender} athletics total is within limit ({total}/{total_limit}).")
            if total and gender == "Male" and (counts["track"], counts["field"]) not in ((3, 2), (2, 3)):
                reviews.append(f"Male athletics participation must use an allowed track/field combination: 3 track + 2 field or 2 track + 3 field; currently {counts['track']} track and {counts['field']} field.")
            if unknown:
                reviews.append("Athletics event type must be classified as track or field: " + ", ".join(unknown))

        status = "INELIGIBLE" if errors else ("NEEDS_REVIEW" if reviews else "ELIGIBLE")
        return {
            "status": status, "errors": errors, "reviews": reviews, "passed": passed,
            "rule_version": self.rules.version, "ipsm_year": self.rules.current_ipsm_year,
            "reference_date": reference_date.isoformat(),
            "competition_level": competition_level,
        }
