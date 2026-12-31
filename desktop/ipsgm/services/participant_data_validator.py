from __future__ import annotations

from collections import defaultdict
import re
from typing import Any


GENDER_ALIASES = {
    "male": "Male",
    "m": "Male",
    "boy": "Male",
    "boys": "Male",
    "female": "Female",
    "f": "Female",
    "girl": "Female",
    "girls": "Female",
    "other": "Other",
}


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _normalize_pin(value: Any) -> str:
    return re.sub(r"\s+", "", _clean_text(value)).upper()


class ParticipantDataValidator:
    """Normalizes extracted participant rows and reports row-level issues.

    This validator intentionally does not decide official age, study-year,
    participation-history, or event-limit eligibility. Those rules belong in
    a separate, configurable eligibility service.
    """

    def validate(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        normalized = [self._normalize_record(record) for record in records]
        pin_rows: dict[str, list[int]] = defaultdict(list)
        for index, item in enumerate(normalized):
            pin = item["record"].get("pin_number", "")
            if pin:
                pin_rows[pin].append(index)

        for pin, indexes in pin_rows.items():
            if len(indexes) > 1:
                # A student may occupy one row for each event in a college sheet.
                if all(len({str(normalized[i]["record"].get(field) or "").casefold()
                            for i in indexes if normalized[i]["record"].get(field)}) <= 1
                       for field in ("participant_name", "gender")):
                    continue
                for index in indexes:
                    normalized[index]["status"] = "invalid"
                    normalized[index]["errors"].append(
                        f"Duplicate PIN '{pin}' appears in rows "
                        + ", ".join(str(i + 1) for i in indexes)
                        + "."
                    )

        valid_count = sum(not item["errors"] for item in normalized)
        return {
            "records": normalized,
            "summary": {
                "total": len(normalized),
                "valid": valid_count,
                "invalid": len(normalized) - valid_count,
                "warnings": sum(bool(item["warnings"]) for item in normalized),
            },
        }

    def _normalize_record(self, source: dict[str, Any]) -> dict[str, Any]:
        from ipsgm.services.participant_workbook_parser import FIELD_ALIASES
        record = {key: value for key, value in source.items() if key in FIELD_ALIASES}
        errors: list[str] = []
        warnings: list[str] = []

        name = _clean_text(record.get("participant_name"))
        record["participant_name"] = re.sub(r"\s+", " ", name)
        if not record["participant_name"]:
            errors.append("Participant name is required.")

        pin = _normalize_pin(record.get("pin_number"))
        record["pin_number"] = pin
        if not pin:
            errors.append("PIN number is required.")

        raw_gender = _clean_text(record.get("gender"))
        if raw_gender:
            gender = GENDER_ALIASES.get(raw_gender.casefold())
            if gender:
                record["gender"] = gender
            else:
                # The students table only accepts Male, Female, Other or NULL.
                # Preserve the row for manual review without passing an invalid
                # value into the database.
                record["gender"] = None
                warnings.append(f"Unrecognized gender value '{raw_gender}'; review manually.")

        return {"record": record, "errors": errors, "warnings": warnings, "status": "invalid" if errors else "valid"}
