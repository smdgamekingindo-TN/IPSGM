from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import re
from typing import Any, Iterable


@dataclass(frozen=True)
class EligibilityRules:
    current_ipsm_year: int = 2026
    commencement_date: date = date(2026, 6, 1)
    max_age_years: int = 21
    athletics_limits: dict[str, dict[str, int]] = field(default_factory=lambda: {
        "Male": {"track": 3, "field": 3},
        "Female": {"track": 2, "field": 2},
    })
    athletics_total_limits: dict[str, int] = field(default_factory=lambda: {"Male": 5, "Female": 4})
    participation_limits: dict[int, int] = field(default_factory=lambda: {1: 3, 2: 2, 3: 1})
    version: str = "IPSGM-2026-27-guidelines-v4"


def _pin_admission_year(pin_number: Any) -> int | None:
    match = re.match(r"^(\\d{2})", str(pin_number or "").strip())
    return 2000 + int(match.group(1)) if match else None


def _age_on(dob_value: Any, on_date: date) -> int | None:
    try:
        dob = date.fromisoformat(str(dob_value or "").strip()[:10])
    except (TypeError, ValueError):
        return None
    return on_date.year - dob.year - ((on_date.month, on_date.day) < (dob.month, dob.day))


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
        participation_history_count: int | None = None,
        participation_history_verified: bool = False,
        college_event_counts: dict[int, dict[str, int]] | None = None,
    ) -> dict[str, Any]:
        errors: list[str] = []
        reviews: list[str] = []
        passed: list[str] = []

        age = _age_on(student.get("date_of_birth"), self.rules.commencement_date)
        if age is None:
            errors.append("Date of birth is missing or invalid; age cannot be verified.")
        elif age >= self.rules.max_age_years:
            errors.append(
                f"Age is {age} on {self.rules.commencement_date.isoformat()}; participants must be under 21."
            )
        else:
            passed.append(f"Age is {age} on {self.rules.commencement_date.isoformat()} (under 21).")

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

        if not participation_history_verified or participation_history_count is None:
            reviews.append("Previous IPSGM participation history has not been verified; record prior participation before final approval.")
        elif study_year is not None:
            limit = self.rules.participation_limits.get(study_year)
            if limit is not None and participation_history_count >= limit:
                errors.append(
                    f"Participation history limit reached: this {study_year}-year student has {participation_history_count} previous participation(s); maximum is {limit}."
                )
            elif limit is not None:
                passed.append(
                    f"Previous IPSGM participation: {participation_history_count}/{limit} allowed for a {study_year}-year student."
                )

        regular = student.get("regular_student")
        training = student.get("industrial_training")
        in_schedule = student.get("industrial_training_in_academic_schedule")
        if regular is True or (training is True and in_schedule is True):
            passed.append("Student is a bona fide regular student or eligible academic-schedule industrial trainee.")
        elif regular is False and not (training is True and in_schedule is True):
            errors.append("Student is not confirmed as a bona fide regular student or eligible academic-schedule industrial trainee.")
        else:
            reviews.append("Student status needs confirmation (regular student / industrial training in academic schedule).")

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
                reviews.append(f"Male athletics combination must be 3 track + 2 field or 2 track + 3 field; currently {counts['track']} track and {counts['field']} field.")
            if unknown:
                reviews.append("Athletics event type must be classified as track or field: " + ", ".join(unknown))

        status = "INELIGIBLE" if errors else ("NEEDS_REVIEW" if reviews else "ELIGIBLE")
        return {
            "status": status, "errors": errors, "reviews": reviews, "passed": passed,
            "rule_version": self.rules.version, "ipsm_year": self.rules.current_ipsm_year,
            "reference_date": self.rules.commencement_date.isoformat(),
            "competition_level": competition_level,
        }
