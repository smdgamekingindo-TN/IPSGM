from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from ipsgm.config import get_data_dir


# Canonical participant fields and common labels seen in registration sheets.
# This is a starter vocabulary, not a fixed workbook template.
FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("college name", "institution", "institute name", "polytechnic name"),
    "pin_number": ("pin", "pin no", "pin number", "student pin", "roll no", "roll number", "enrollment no", "enrolment no", "admission number", "పిన్ నంబర్"),
    "participant_name": ("name", "student name", "name of student", "name of the student", "participant", "participant name", "competitor name", "పేరు"),
    "gender": ("gender", "sex", "boy girl", "boys/girls", "పురుషుడు స్త్రీ"),
    "date_of_birth": ("dob", "date of birth", "birth date", "పుట్టిన తేదీ"),
    "year_or_branch": ("year", "studying year", "class", "course year", "branch", "department", "కోర్సు"),
    "college_name": ("college", "college name", "institution", "institute name", "polytechnic name", "కళాశాల"),
    "college_code": ("college code", "institution code", "college id", "institution id"),
    "sports": ("sports", "sport", "sports events", "sport events"),
    "games": ("games", "game", "games events", "game events"),
    "mobile": ("mobile", "mobile no", "phone", "contact number", "student mobile"),
    "regular_student": ("regular student", "is regular student", "regular", "bona fide regular student"),
    "industrial_training": ("industrial training", "is industrial trainee", "industrial trainee"),
    "industrial_training_in_academic_schedule": (
        "industrial training in academic schedule", "training in academic schedule",
        "industrial training included in academic schedule",
    ),
    # Shared IPSGM workbook fields used by the multi-sheet importer.
    "full_name": ("staff name", "faculty name", "employee name", "full name", "name of staff"),
    "staff_code": ("staff code", "employee id", "staff id", "cfms id"),
    "designation": ("designation", "job title"),
    "staff_category": ("staff category", "employee category"),
    "room_number": ("room number", "room no", "room"),
    "capacity": ("capacity", "room capacity", "room limit"),
    "room_type": ("room type", "accommodation type"),
    "score": ("score", "points", "numerical score"),
    "district": ("district",),
    "student_strength": ("student strength", "total strength"),
    "contact_person": ("contact person", "coordinator"),
    "contact_phone": ("contact phone", "coordinator phone"),
}

REQUIRED_FIELDS = ("participant_name", "pin_number")

# The mobile review screen keeps extracted rows in memory, so bound workbook
# expansion and worksheet dimensions before parsing.
MAX_FILE_SIZE = 25 * 1024 * 1024
MAX_UNCOMPRESSED_SIZE = 100 * 1024 * 1024
MAX_SHEETS = 20
MAX_ROWS = 50_000
MAX_COLUMNS = 100


def normalize_header(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


@dataclass(frozen=True)
class ColumnMatch:
    source_header: str
    target_field: str
    confidence: float
    method: str
    source_index: int


class ParticipantWorkbookParser:
    """Detects likely participant tables and proposes field mappings."""

    def __init__(self, aliases: dict[str, tuple[str, ...]] | None = None):
        self.aliases = {key: tuple(values) for key, values in (aliases or FIELD_ALIASES).items()}
        self.alias_store = Path(get_data_dir()) / "import_header_aliases.json"
        self._load_custom_aliases()

    def _load_custom_aliases(self):
        try:
            stored = json.loads(self.alias_store.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(stored, dict):
            return
        for field, aliases in stored.items():
            if field not in self.aliases or not isinstance(aliases, list):
                continue
            merged = list(self.aliases[field])
            for alias in aliases:
                text = str(alias).strip()
                if text and normalize_header(text) not in {normalize_header(item) for item in merged}:
                    merged.append(text)
            self.aliases[field] = tuple(merged)

    def add_custom_alias(self, alias: str, field: str):
        if field not in self.aliases:
            raise ValueError(f"Unknown IPSGM destination field: {field}")
        alias = str(alias or "").strip()
        normalized = normalize_header(alias)
        if len(normalized) < 2:
            raise ValueError("Enter a meaningful Excel header alias.")
        custom = {}
        try:
            custom = json.loads(self.alias_store.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            pass
        if not isinstance(custom, dict):
            custom = {}
        values = custom.setdefault(field, [])
        if not isinstance(values, list):
            values = custom[field] = []
        if normalized not in {normalize_header(item) for item in values}:
            values.append(alias)
        self.alias_store.parent.mkdir(parents=True, exist_ok=True)
        self.alias_store.write_text(json.dumps(custom, ensure_ascii=False, indent=2), encoding="utf-8")
        self._load_custom_aliases()

    def inspect(self, path: str | Path, scan_rows: int = 30, header_row_overrides: dict[str, int] | None = None) -> dict[str, Any]:
        source = Path(path)
        if source.suffix.lower() not in {".xlsx", ".xlsm"}:
            raise ValueError("Only .xlsx and .xlsm workbooks are supported.")
        if not source.is_file():
            raise ValueError("The selected workbook does not exist.")
        if source.stat().st_size == 0:
            raise ValueError("The selected workbook is empty.")
        if source.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("Workbook exceeds the 25 MB import limit.")
        try:
            with zipfile.ZipFile(source) as archive:
                members = archive.infolist()
                expanded_size = sum(member.file_size for member in members)
                if len(members) > 10_000:
                    raise ValueError("Workbook contains too many internal file entries.")
                if expanded_size > MAX_UNCOMPRESSED_SIZE:
                    raise ValueError("Workbook expands beyond the 100 MB safety limit.")
                if any(member.file_size > 0 and member.compress_size == 0 for member in members):
                    raise ValueError("Workbook contains an invalid compressed entry.")
                if any(
                    member.compress_size > 0 and member.file_size / member.compress_size > 200
                    for member in members
                ):
                    raise ValueError("Workbook contains an unusually highly-compressed entry.")
        except zipfile.BadZipFile as exc:
            raise ValueError("Could not open this workbook. It may be damaged or password-protected.") from exc
        try:
            workbook = load_workbook(source, read_only=True, data_only=True)
        except Exception as exc:
            raise ValueError(
                "Could not read this workbook. It may be damaged, encrypted, or not a valid Excel file."
            ) from exc
        try:
            sheets = []
            if len(workbook.worksheets) > MAX_SHEETS:
                raise ValueError(f"Workbook contains more than {MAX_SHEETS} worksheets.")
            for ws in workbook.worksheets:
                if ws.max_column and ws.max_column > MAX_COLUMNS:
                    raise ValueError(
                        f"Worksheet '{ws.title}' exceeds the {MAX_COLUMNS}-column import limit."
                    )
                if ws.max_row and ws.max_row > MAX_ROWS:
                    raise ValueError(
                        f"Worksheet '{ws.title}' exceeds the {MAX_ROWS}-row import limit."
                    )
                override = (header_row_overrides or {}).get(ws.title)
                if override is not None:
                    if not isinstance(override, int) or isinstance(override, bool) or override < 1 or override > MAX_ROWS:
                        raise ValueError(f"Worksheet '{ws.title}': header row must be between 1 and {MAX_ROWS}.")
                    values = next(ws.iter_rows(min_row=override, max_row=override, max_col=MAX_COLUMNS, values_only=True), ())
                    headers = [str(value).strip() if value is not None else "" for value in values]
                    score = len({m.target_field for m in self.suggest_mappings(headers)})
                    nonempty = sum(bool(value) for value in headers)
                    if nonempty < 2:
                        raise ValueError(f"Worksheet '{ws.title}': selected header row {override} is empty or has fewer than two columns.")
                    header = (override, headers, score, nonempty)
                else:
                    header = self._find_header(ws, scan_rows)
                if header is None:
                    sheets.append({"sheet": ws.title, "status": "no_table_detected", "header_row": None, "columns": [], "records": []})
                    continue
                header_row, headers, score, _nonempty = header
                matches = self.suggest_mappings(headers)
                source_rows = self._read_source_rows(ws, header_row)
                source_columns = [{"index": index, "header": header} for index, header in enumerate(headers)]
                event_columns = self._read_event_columns(headers, source_rows)
                form_title = self._read_form_title(ws, header_row)
                records = self._read_records_from_rows(source_rows, matches, source_columns)
                sheets.append({
                    "sheet": ws.title,
                    "form_title": form_title,
                    "status": "candidate" if score >= 2 else "review",
                    "header_row": header_row,
                    "header_score": score,
                    "columns": headers,
                    "source_columns": source_columns,
                    "event_columns": event_columns,
                    "source_rows": source_rows,
                    "mappings": [m.__dict__ for m in matches],
                    "unmapped_columns": [h for h in headers if normalize_header(h) and not any(m.source_header == h for m in matches)],
                    "records": records,
                    "record_count": len(records),
                })
            return {"file_name": source.name, "sheets": sheets}
        finally:
            workbook.close()

    def _find_header(self, ws, scan_rows: int):
        best = None
        if scan_rows < 1 or scan_rows > 100:
            raise ValueError("Header scan rows must be between 1 and 100.")
        for row_index, row in enumerate(
            ws.iter_rows(min_row=1, max_row=scan_rows, max_col=MAX_COLUMNS, values_only=True),
            start=1,
        ):
            values = [str(v).strip() if v is not None else "" for v in row]
            matches = self.suggest_mappings(values)
            score = len({m.target_field for m in matches if m.confidence >= 0.72})
            nonempty = sum(bool(v) for v in values)
            if nonempty >= 2 and (
                best is None
                or score > best[2]
                or (score == best[2] and nonempty > best[3])
            ):
                best = (row_index, values, score, nonempty)
        # A title, instruction paragraph, or note row can contain more
        # non-empty cells than the real table header. Never treat such a row
        # as a header unless at least two distinct known fields are detected.
        if best is None or best[2] < 2:
            return None
        return best

    def suggest_mappings(self, headers: list[str]) -> list[ColumnMatch]:
        result: list[ColumnMatch] = []
        used_fields: set[str] = set()
        for source_index, header in enumerate(headers):
            normalized = normalize_header(header)
            if not normalized:
                continue
            best_field, best_score, method = None, 0.0, "fuzzy"
            for field, aliases in self.aliases.items():
                for alias in aliases:
                    candidate = normalize_header(alias)
                    if normalized == candidate:
                        score, current_method = 1.0, "exact_alias"
                    elif (
                        len(candidate) >= 4
                        and (
                            re.search(rf"(?<!\w){re.escape(candidate)}(?!\w)", normalized)
                            or re.search(rf"(?<!\w){re.escape(normalized)}(?!\w)", candidate)
                        )
                    ):
                        score, current_method = 0.86, "whole_word"
                    else:
                        score, current_method = SequenceMatcher(None, normalized, candidate).ratio(), "fuzzy"
                    if score > best_score:
                        best_field, best_score, method = field, score, current_method
            if best_field and best_score >= 0.72 and best_field not in used_fields:
                result.append(ColumnMatch(str(header), best_field, round(best_score, 3), method, source_index))
                used_fields.add(best_field)
        return result

    @staticmethod
    def _read_form_title(ws, header_row: int) -> str:
        """Capture the form title above the table header for roster-only forms."""
        parts = []
        for row in ws.iter_rows(min_row=1, max_row=max(1, min(header_row - 1, 8)),
                                max_col=MAX_COLUMNS, values_only=True):
            for value in row:
                if isinstance(value, str) and value.strip():
                    parts.append(" ".join(value.split()))
        return " ".join(dict.fromkeys(parts))

    @staticmethod
    def _read_event_columns(headers: list[str], source_rows: list[list[Any]]) -> list[dict[str, Any]]:
        """Reconstruct event labels from college forms with merged group headers.

        Official Games forms put the sport name in the main header row and
        Singles/Doubles in a later subheader row. The parser reads values only,
        so merged blank cells are reconstructed by carrying the nearest event
        group label to the right for those explicit subheaders.
        """
        event_columns = {
            index: str(header).strip()
            for index, header in enumerate(headers)
            if header is not None and str(header).strip()
        }
        subheader_row = None
        for row in source_rows[:8]:
            tokens = {normalize_header(value) for value in row if value is not None}
            if tokens & {"single", "singles", "double", "doubles"}:
                subheader_row = row
                break
        if subheader_row is not None:
            for index, value in enumerate(subheader_row):
                token = normalize_header(value)
                if token not in {"single", "singles", "double", "doubles"}:
                    continue
                parent = next(
                    (str(headers[column]).strip()
                     for column in range(min(index, len(headers) - 1), -1, -1)
                     if headers[column] is not None and str(headers[column]).strip()),
                    "",
                )
                if parent:
                    suffix = "Singles" if token in {"single", "singles"} else "Doubles"
                    event_columns[index] = f"{parent} {suffix}"
        return [
            {"index": index, "header": label}
            for index, label in sorted(event_columns.items())
        ]

    @staticmethod
    def _read_source_rows(ws, header_row: int) -> list[list[Any]]:
        rows = []
        for row in ws.iter_rows(
            min_row=header_row + 1,
            max_row=MAX_ROWS,
            max_col=MAX_COLUMNS,
            values_only=True,
        ):
            values = list(row)
            if any(value is not None and str(value).strip() for value in values):
                rows.append(values)
        return rows

    @staticmethod
    def _read_records_from_rows(source_rows, matches, source_columns) -> list[dict[str, Any]]:
        # Match by source index, not header text: Excel workbooks may contain
        # duplicate or blank column labels, and header-text matching can map the
        # wrong physical column into a database field.
        column_map = {match.source_index: match.target_field for match in matches}
        records = []
        for row in source_rows:
            record = {}
            for index, field in column_map.items():
                if field and index < len(row):
                    value = row[index]
                    record[field] = value.isoformat() if hasattr(value, "isoformat") else value
            if record:
                records.append(record)
        return records
