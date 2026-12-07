from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable


@dataclass(frozen=True)
class EligibilityRules:
    """Transcribed IPSGM rule values; unresolved rules remain review-only."""

    reference_date: date = date(2026, 6, 1)
    maximum_age_exclusive: int = 21
    athletics_limits: dict[str, dict[str, int]] = field(default_factory=lambda: {
        "Male": {"track": 4, "field": 2},
        "Female": {"track": 2, "field": 2},
    })
    athletics_total_limits: dict[str, int] = field(default_factory=lambda: {
        "Male": 5,
        "Female": 4,
    })
    version: str = "IPSGM-2026-27-guidelines-transcribed-v2"
    participation_history_requires_review: bool = True
    regional_to_state_requires_review: bool = True


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _age_on(birth_date: date, reference_date: date) -> int:
    return reference_date.year - birth_date.year - (
        (reference_date.month, reference_date.day) < (birth_date.month, birth_date.day)
    )


class ParticipantEligibilityService:
    """Explainable eligibility checks; unresolved official rules yield NEEDS_REVIEW."""

    def __init__(self, rules: EligibilityRules | None = None):
        self.rules = rules or EligibilityRules()

    def evaluate(
        self,
        student: dict[str, Any],
        competition_level: str,
        proposed_events: Iterable[dict[str, Any]] = (),
        existing_events: Iterable[dict[str, Any]] = (),
    ) -> dict[str, Any]:
        errors: list[str] = []
        reviews: list[str] = []
        passed: list[str] = []

        dob = _as_date(student.get("date_of_birth"))
        if dob is None:
            reviews.append("Date of birth is missing or cannot be parsed.")
        elif dob > self.rules.reference_date:
            errors.append("Date of birth is after the eligibility reference date.")
        else:
            age = _age_on(dob, self.rules.reference_date)
            if age >= self.rules.maximum_age_exclusive:
                errors.append(
                    f"Age is {age} on {self.rules.reference_date.isoformat()}; "
                    f"the rule requires under {self.rules.maximum_age_exclusive}."
                )
            else:
                passed.append(f"Age requirement satisfied ({age} on {self.rules.reference_date.isoformat()}).")

        regular = student.get("regular_student")
        training = student.get("industrial_training")
        training_in_schedule = student.get("industrial_training_in_academic_schedule")
        status_confirmed = regular is True or (training is True and training_in_schedule is True)
        status_rejected = regular is False and not (training is True and training_in_schedule is True)
        if status_confirmed:
            passed.append("Student status confirmed as regular or eligible academic-schedule industrial training.")
        elif status_rejected:
            errors.append("Student is not confirmed as a bona fide regular student or eligible industrial trainee.")
        else:
            reviews.append("Student status needs confirmation (regular student / industrial training in academic schedule).")

        gender = str(student.get("gender") or "").strip().title()
        if gender not in self.rules.athletics_limits:
            reviews.append("Gender/category is missing or outside the configured athletics categories.")
        else:
            level_events = [
                item for item in list(existing_events) + list(proposed_events)
                if str(item.get("competition_level") or competition_level).casefold()
                == competition_level.casefold()
            ]
            event_keys = {}
            for item in level_events:
                event_key = item.get("event_id")
                if event_key is None:
                    event_key = str(item.get("event_name") or "").strip().casefold()
                if event_key in (None, ""):
                    continue
                event_keys.setdefault(str(event_key), 0)
                event_keys[str(event_key)] += 1
            duplicates = [key for key, count in event_keys.items() if count > 1]
            if duplicates:
                errors.append(
                    "Duplicate event participation detected for event identifier(s): "
                    + ", ".join(duplicates)
                )
            athletics = [
                item for item in level_events
                if str(item.get("sport_type") or "").casefold() == "athletics"
            ]
            counts = {"track": 0, "field": 0}
            unknown_types = []
            for item in athletics:
                event_type = str(item.get("event_type") or "").casefold()
                if event_type in counts:
                    counts[event_type] += 1
                else:
                    unknown_types.append(str(item.get("event_name") or "Unnamed athletics event"))
            limits = self.rules.athletics_limits[gender]
            for event_type, limit in limits.items():
                if counts[event_type] > limit:
                    errors.append(
                        f"{gender} athletics limit exceeded: {counts[event_type]} {event_type} "
                        f"events; maximum is {limit}."
                    )
                else:
                    passed.append(f"{gender} athletics {event_type} count is within the limit ({counts[event_type]}/{limit}).")
            total_limit = self.rules.athletics_total_limits[gender]
            total_events = sum(counts.values())
            if total_events > total_limit:
                errors.append(
                    f"{gender} athletics total exceeded: {total_events} events; "
                    f"maximum is {total_limit}."
                )
            else:
                passed.append(
                    f"{gender} athletics total is within the limit ({total_events}/{total_limit})."
                )
            if gender == "Male" and total_events > 0:
                valid_compositions = {(3, 2), (4, 1)}
                if (counts["track"], counts["field"]) not in valid_compositions:
                    reviews.append(
                        "Confirm the boys athletics event mix against the official "
                        "3-track/2-field or 4-track/1-field combination."
                    )
            if unknown_types:
                reviews.append(
                    "Athletics event type must be classified as track or field: "
                    + ", ".join(unknown_types)
                )

        if self.rules.participation_history_requires_review:
            reviews.append("Previous participation-history rule requires official interpretation.")
        if self.rules.regional_to_state_requires_review and competition_level.casefold() == "state":
            reviews.append("Regional-to-State qualification must be confirmed.")

        status = "INELIGIBLE" if errors else ("NEEDS_REVIEW" if reviews else "ELIGIBLE")
        return {
            "status": status,
            "errors": errors,
            "reviews": reviews,
            "passed": passed,
            "rule_version": self.rules.version,
            "reference_date": self.rules.reference_date.isoformat(),
            "competition_level": competition_level,
        }
