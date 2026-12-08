from __future__ import annotations

from datetime import date, datetime
from typing import Any

from ipsgm.services.participant_workbook_parser import FIELD_ALIASES, normalize_header


TARGET_FIELDS = tuple(FIELD_ALIASES)
FIELD_LABELS = {
    "pin_number": "PIN Number",
    "participant_name": "Participant Name",
    "gender": "Gender",
    "date_of_birth": "Date of Birth",
    "year_or_branch": "Year / Branch",
    "college_name": "College Name",\n    "college_code": "College Code",
    "event_name": "Event / Game",
    "mobile": "Mobile Number",
}


def _plain(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


class ParticipantMappingService:
    """Applies operator-confirmed source-column-to-field mappings."""

    def map_rows(
        self,
        source_rows: list[list[Any]],
        column_mapping: dict[int, str],
    ) -> list[dict[str, Any]]:
        invalid_indexes = [
            index for index in column_mapping
            if not isinstance(index, int) or isinstance(index, bool) or index < 0
        ]
        if invalid_indexes:
            raise ValueError("Source column indexes must be non-negative integers.")

        invalid_fields = set(column_mapping.values()) - set(TARGET_FIELDS) - {""}
        if invalid_fields:
            raise ValueError(f"Unknown target fields: {', '.join(sorted(invalid_fields))}")

        used = [field for field in column_mapping.values() if field]
        duplicates = sorted({field for field in used if used.count(field) > 1})
        if duplicates:
            labels = ", ".join(FIELD_LABELS.get(field, field) for field in duplicates)
            raise ValueError(f"Map only one source column to each field. Duplicated: {labels}")

        records = []
        for row in source_rows:
            record = {}
            for raw_index, field in column_mapping.items():
                if not field or raw_index >= len(row):
                    continue
                record[field] = _plain(row[raw_index])
            if any(value is not None and str(value).strip() for value in record.values()):
                records.append(record)
        return records

    @staticmethod
    def suggested_index_mapping(source_columns: list[dict[str, Any]], suggestions: list[dict[str, Any]]) -> dict[int, str]:
        mapping: dict[int, str] = {}
        for column in source_columns:
            header = normalize_header(column.get("header"))
            suggestion = next(
                (item for item in suggestions if normalize_header(item.get("source_header")) == header),
                None,
            )
            if suggestion:
                mapping[int(column["index"])] = str(suggestion["target_field"])
        return mapping
