from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import re
from typing import Any, Iterable


@dataclass(frozen=True)
class EligibilityRules:
    """Transcribed IPSGM rule values; unresolved rules remain review-only."""

    current_ipsm_year: int = 2026
    athletics_limits: dict[str, dict[str, int]] = field(default_factory=lambda: {
        "Male": {"track": 4, "field": 2},
        "Female": {"track": 2, "field": 2},
    })
    athletics_total_limits: dict[str, int] = field(default_factory=lambda: {
        "Male": 5,
        "Female": 4,
    })
    version: str = "IPSGM-2026-27-guidelines-transcribed-v3"


def _pin_admission_year(pin_number: Any) -> int | None:
    """Read the first two PIN digits as the admission year (e.g. 24 -> 2024)."""
    match = re.match(r"^(\d{2})", str(pin_number or "").strip())
    return 2000 + int(match.group(1)) if match else None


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

        admission_year = _pin_admission_year(student.get("pin_number"))
        first_eligible_year = self.rules.current_ipsm_year - 2
        if admission_year is None:
            errors.append("PIN format is invalid; the first two digits must identify the admission year.")
        elif admission_year < first_eligible_year or admission_year > self.rules.current_ipsm_year:
            errors.append(
                f"PIN admission year {admission_year} is outside the eligible range "
                f"{first_eligible_year}-{self.rules.current_ipsm_year} for IPSGM {self.rules.current_ipsm_year}."
            )
        else:
            study_year = self.rules.current_ipsm_year - admission_year + 1
            suffix = "st" if study_year == 1 else "nd" if study_year == 2 else "rd"
            passed.append(f"PIN admission year {admission_year} is eligible as a {study_year}{suffix}-year student.")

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
            if total_events > 0:
                required = (3, 2) if gender == "Male" else (2, 2)
                if (counts["track"], counts["field"]) != required:
                    reviews.append(
                        f"{gender} athletics participation must total {required[0]} track "
                        f"and {required[1]} field events; current entries are "
                        f"{counts['track']} track and {counts['field']} field."
                    )
            if unknown_types:
                reviews.append(
                    "Athletics event type must be classified as track or field: "
                    + ", ".join(unknown_types)
                )

        status = "INELIGIBLE" if errors else ("NEEDS_REVIEW" if reviews else "ELIGIBLE")
        return {
            "status": status,
            "errors": errors,
            "reviews": reviews,
            "passed": passed,
            "rule_version": self.rules.version,
            "ipsm_year": self.rules.current_ipsm_year,
            "reference_date": str(self.rules.current_ipsm_year),
            "competition_level": competition_level,
        }
