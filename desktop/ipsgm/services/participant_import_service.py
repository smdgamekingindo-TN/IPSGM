from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from ipsgm.repositories.student_repository import StudentRepository


class ParticipantImportService:
    """Imports college-submitted participant rows and preserves their event choices."""

    STUDENT_FIELDS = {
        "pin_number", "participant_name", "gender", "date_of_birth",
        "year_or_branch", "mobile", "regular_student", "industrial_training",
        "industrial_training_in_academic_schedule",
    }

    EVENT_ALIASES = {
        "100 mts": "100 metres", "100m": "100 metres",
        "200 mts": "200 metres", "200m": "200 metres",
        "400 mts": "400 metres", "400m": "400 metres",
        "800 mts": "800 metres", "800m": "800 metres",
        "1500 mts": "1500 metres", "1500m": "1500 metres",
        "volley ball": "volleyball", "kho kho": "kho-kho",
        "kho-kho": "kho-kho", "khokho": "kho-kho",
        "cricket": "cricket", "kabaddi": "kabaddi",
        "volleyball": "volleyball", "chess": "chess",
        "ball badminton": "ball badminton", "ballbadminton": "ball badminton",
        "tt": "table tennis singles", "table tennis": "table tennis singles",
        "tabletennis": "table tennis singles", "badminton": "badminton singles",
        "tt singles": "table tennis singles",
        "tt doubles": "table tennis doubles",
        "table tennis singles": "table tennis singles",
        "table tennis doubles": "table tennis doubles",
        "badminton singles": "badminton singles",
        "badminton doubles": "badminton doubles",
        "badminton (singles)": "badminton singles",
        "badminton (doubles)": "badminton doubles",
        "100 meters": "100 metres", "100 meter": "100 metres",
        "200 meters": "200 metres", "200 meter": "200 metres",
        "400 meters": "400 metres", "400 meter": "400 metres",
        "800 meters": "800 metres", "800 meter": "800 metres",
        "1500 meters": "1500 metres", "1500 meter": "1500 metres",
        "100m relay": "100m × 4 relay", "100m x 4 relay": "100m × 4 relay",
        "100 m x 4 relay": "100m × 4 relay", "100m×4 relay": "100m × 4 relay",
        "4x100 relay": "100m × 4 relay", "4 x 100 relay": "100m × 4 relay",
        "4x400 relay": "400m × 4 relay", "4 x 400 relay": "400m × 4 relay",
        "400m x 4 relay": "400m × 4 relay", "400 m x 4 relay": "400m × 4 relay",
        "400m×4 relay": "400m × 4 relay", "400m×4relay": "400m × 4 relay",
        "shotput": "shot put", "longjump": "long jump",
        "highjump": "high jump", "triplejump": "triple jump",
        "ballbadminton": "ball badminton",
    }

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.students = StudentRepository(connection)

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
        raise ValueError(f"Expected yes/no student-status value, received: {value}")

    @staticmethod
    def _event_labels(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple, set)):
            raw = [str(item).strip() for item in value]
        else:
            raw = re.split(r"[,;|\n]+", str(value))
        result = []
        seen = set()
        for item in raw:
            label = " ".join(item.split()).strip(" ,")
            # Explicit combined labels mean both competitions. A plain
            # generic racket-sport label is handled as Singles by the alias map.
            combined = re.fullmatch(
                r"(table\s*tennis|badminton)\s*(?:\(\s*)?singles\s*(?:/|&|and)\s*doubles\s*\)?",
                label, flags=re.IGNORECASE,
            )
            labels = (
                [f"{combined.group(1).title()} Singles", f"{combined.group(1).title()} Doubles"]
                if combined else [label]
            )
            for expanded in labels:
                key = expanded.casefold()
                if expanded and key not in seen:
                    seen.add(key)
                    result.append(expanded)
        return result

    @staticmethod
    def _normalize_event_label(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", value.casefold())

    def _normalized_alias(self, label: str) -> str:
        event_label = re.sub(r"^(sports|games)\s*:\s*", "", label, flags=re.IGNORECASE).strip()
        alias_key = self._normalize_event_label(event_label)
        aliases = {
            self._normalize_event_label(key): value
            for key, value in self.EVENT_ALIASES.items()
        }
        return self._normalize_event_label(aliases.get(alias_key, event_label))

    @staticmethod
    def _canonical_gender(gender: str | None):
        gender_key = str(gender or "").strip().casefold()
        return {
            "m": "Male", "male": "Male", "boy": "Male", "boys": "Male",
            "f": "Female", "female": "Female", "girl": "Female", "girls": "Female",
        }.get(gender_key, gender)

    def _matching_event_rows(self, label: str):
        normalized = self._normalized_alias(label)
        rows = self.connection.execute(
            """SELECT id, event_name, event_code, chest_short_code,
                      gender_category, sport_type
               FROM events WHERE is_active=1"""
        ).fetchall()
        return [
            row for row in rows
            if normalized in {
                self._normalize_event_label(row["event_name"]),
                self._normalize_event_label(row["event_code"]),
                self._normalize_event_label(row["chest_short_code"] or ""),
            }
        ]

    def _match_event(self, label: str, gender: str | None):
        expected_gender = self._canonical_gender(gender)
        matches = [
            row for row in self._matching_event_rows(label)
            if row["gender_category"] == expected_gender
        ]
        return matches[0] if len(matches) == 1 else None

    def _event_match_reason(self, label: str, gender: str | None) -> str:
        expected_gender = self._canonical_gender(gender)
        matches = self._matching_event_rows(label)
        if not matches:
            return (
                f"No exact active official event matches '{label}' for "
                f"{expected_gender or 'unspecified gender'} by event name, code, or chest code. "
                "Check the Excel heading and Events setup."
            )
        same_gender = [row for row in matches if row["gender_category"] == expected_gender]
        if len(same_gender) > 1:
            options = ", ".join(
                f"{row['event_name']} ({row['sport_type']})" for row in same_gender
            )
            return f"'{label}' matches multiple active official events for {expected_gender}: {options}."
        if not same_gender:
            available = ", ".join(sorted({str(row["gender_category"]) for row in matches}))
            return (
                f"'{label}' exists in active events, but only for {available}; "
                f"the participant is {expected_gender or 'unspecified'}."
            )
        return (
            f"'{label}' matched an active event but is ambiguous. "
            "Check duplicate event names or codes in Events setup."
        )

    def import_records(
        self,
        *,
        college_id: int,
        source_file: str,
        source_sheet: str,
        records: list[dict[str, Any]],
        invalid_count: int = 0,
    ) -> dict[str, Any]:
        if not records:
            raise ValueError("There are no valid participant records to import.")
        if invalid_count < 0:
            raise ValueError("Invalid row count cannot be negative.")
        # Acquire SQLite's write reservation before duplicate checks. A savepoint
        # alone is deferred and would allow two importers to pass the same lookup.
        batch_id = str(uuid.uuid4())
        pending_students = []
        duplicate_choices = []
        duplicates = []
        inserted_ids = []
        preference_counts = {"matched": 0, "unmatched": 0}
        preference_details: list[dict[str, Any]] = []
        total = len(records) + invalid_count
        self.connection.execute("SAVEPOINT participant_import")
        try:
            self.connection.execute(
                "UPDATE colleges SET updated_at=updated_at WHERE id=?",
                (college_id,),
            )
            college = self.connection.execute(
                "SELECT id, is_active FROM colleges WHERE id=?", (college_id,)
            ).fetchone()
            if college is None or not college["is_active"]:
                raise ValueError("Select an active college before importing participants.")

            seen_pins: set[str] = set()
            for index, record in enumerate(records, start=1):
                pin = re.sub(r"\s+", "", str(record.get("pin_number") or "")).upper()
                name = " ".join(str(record.get("participant_name") or "").split())
                if not pin or not name:
                    raise ValueError(f"Record {index} is missing a required PIN or participant name.")
                # Keep the source category in the saved preference label so
                # Sports and Games remain distinguishable after import.
                labels = [
                    *(f"Sports: {label}" for label in self._event_labels(record.get("sports"))),
                    *(f"Games: {label}" for label in self._event_labels(record.get("games"))),
                    *self._event_labels(record.get("event_name")),
                ]
                labels = list(dict.fromkeys(labels))

                if pin in seen_pins:
                    duplicates.append({
                        "row": index,
                        "pin_number": pin,
                        "student_id": None,
                        "reason": "duplicate_in_workbook",
                    })
                    continue
                seen_pins.add(pin)

                existing = self.students.find_by_pin(college_id, pin)
                if existing is not None:
                    existing_name = " ".join(str(existing["participant_name"] or "").split()).casefold()
                    existing_gender = str(existing["gender"] or "").strip().casefold()
                    incoming_name = name.casefold()
                    incoming_gender = str(record.get("gender") or "").strip().casefold()
                    identity_mismatch = (
                        existing_name != incoming_name
                        or (
                            existing_gender and incoming_gender
                            and existing_gender != incoming_gender
                        )
                    )
                    if identity_mismatch:
                        # A PIN is the participant's identity key. Never attach
                        # another person's events to an existing student when a
                        # workbook reuses that PIN for a different name/gender.
                        duplicates.append({
                            "row": index,
                            "pin_number": pin,
                            "student_id": int(existing["id"]),
                            "reason": "identity_conflict",
                            "existing_name": existing["participant_name"],
                            "incoming_name": name,
                            "existing_gender": existing["gender"],
                            "incoming_gender": record.get("gender"),
                        })
                        continue
                    duplicates.append({
                        "row": index,
                        "pin_number": pin,
                        "student_id": existing["id"],
                        "reason": "already_registered",
                    })
                    duplicate_choices.append((int(existing["id"]), labels, record.get("gender")))
                    continue

                payload = {key: record.get(key) for key in self.STUDENT_FIELDS}
                training = self._bool_or_none(record.get("industrial_training"))
                regular = self._bool_or_none(record.get("regular_student"))
                if regular is None:
                    # Student lists submitted by colleges are regular-student
                    # rosters unless the workbook explicitly identifies trainees.
                    regular = 0 if training == 1 else 1
                payload.update({
                    "college_id": college_id,
                    "pin_number": pin,
                    "participant_name": name,
                    "regular_student": regular,
                    "industrial_training": training if training is not None else 0,
                    "industrial_training_in_academic_schedule": (
                        self._bool_or_none(record.get("industrial_training_in_academic_schedule"))
                        if self._bool_or_none(record.get("industrial_training_in_academic_schedule")) is not None
                        else 0
                    ),
                    "source_import_batch": batch_id,
                })
                pending_students.append((payload, labels))

            for payload, labels in pending_students:
                student_id = self.students.create(payload)
                inserted_ids.append((student_id, labels, payload.get("gender")))

            status = "COMPLETED_WITH_SKIPS" if duplicates or invalid_count else "COMPLETED"
            self.connection.execute(
                """INSERT INTO import_batches
                   (id, college_id, source_file, source_sheet, status, total_rows,
                    inserted_rows, duplicate_rows, invalid_rows)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (batch_id, college_id, source_file, source_sheet, status, total,
                 len(pending_students), len(duplicates), invalid_count),
            )
            for student_id, labels, gender in inserted_ids + duplicate_choices:
                # Re-importing a workbook after an event-matching update must
                # also repair old combined Singles/Doubles choices that were
                # previously stored as one unmatched preference.
                legacy_rows = self.connection.execute(
                    """SELECT id, source_event_name FROM participant_event_preferences
                       WHERE student_id=? AND match_status='UNMATCHED'""",
                    (student_id,),
                ).fetchall()
                for legacy in legacy_rows:
                    category = re.match(
                        r"^(sports|games)\s*:\s*(.*)$",
                        str(legacy["source_event_name"]), flags=re.IGNORECASE,
                    )
                    if not category:
                        continue
                    expanded = self._event_labels(category.group(2))
                    if len(expanded) > 1:
                        self.connection.execute(
                            "DELETE FROM participant_event_preferences WHERE id=?",
                            (int(legacy["id"]),),
                        )

                for label in labels:
                    matched = self._match_event(label, gender)
                    stored_label = label
                    if matched is not None:
                        bare_label = re.sub(r"^(sports|games)\s*:\s*", "", label, flags=re.IGNORECASE).strip()
                        prefix = "Sports" if str(matched["sport_type"]).casefold() == "athletics" else "Games"
                        stored_label = f"{prefix}: {bare_label}"
                    existing_preference = self.connection.execute(
                        """SELECT id FROM participant_event_preferences
                           WHERE student_id=? AND source_event_name IN (?, ?)
                           ORDER BY id LIMIT 1""",
                        (student_id, stored_label, label),
                    ).fetchone()
                    values = (
                        matched["id"] if matched else None,
                        "MATCHED" if matched else "UNMATCHED",
                        batch_id,
                    )
                    if existing_preference:
                        self.connection.execute(
                            """UPDATE participant_event_preferences
                               SET source_event_name=?, event_id=?, match_status=?, import_batch_id=?
                               WHERE id=?""",
                            (stored_label, *values, int(existing_preference["id"])),
                        )
                    else:
                        self.connection.execute(
                            """INSERT INTO participant_event_preferences
                               (student_id, import_batch_id, source_event_name, event_id, match_status)
                               VALUES (?, ?, ?, ?, ?)""",
                            (student_id, batch_id, stored_label, values[0], values[1]),
                        )
                    preference_counts["matched" if matched else "unmatched"] += 1
                    student_identity = self.connection.execute(
                        "SELECT pin_number, participant_name FROM students WHERE id=?",
                        (int(student_id),),
                    ).fetchone()
                    preference_details.append({
                        "student_id": int(student_id),
                        "pin_number": str(student_identity["pin_number"]) if student_identity else "",
                        "participant_name": str(student_identity["participant_name"]) if student_identity else "",
                        "source_event_name": re.sub(
                            r"^(sports|games)\s*:\s*", "", label, flags=re.IGNORECASE
                        ),
                        "event_name": str(matched["event_name"]) if matched else None,
                        "status": "MATCHED" if matched else "PENDING",
                        "reason": "" if matched else self._event_match_reason(label, gender),
                    })
            self.connection.execute("RELEASE SAVEPOINT participant_import")
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT participant_import")
            self.connection.execute("RELEASE SAVEPOINT participant_import")
            raise

        return {
            "batch_id": batch_id,
            "status": status,
            "total_rows": total,
            "inserted": len(pending_students),
            "duplicates": duplicates,
            "invalid": invalid_count,
            "event_preferences": preference_counts,
            "event_preference_details": preference_details,
        }

    def list_batches(self, college_id: int | None = None):
        if college_id is None:
            return self.connection.execute(
                """SELECT b.*, c.college_code, c.name AS college_name
                   FROM import_batches b JOIN colleges c ON c.id=b.college_id
                   ORDER BY b.created_at DESC"""
            ).fetchall()
        return self.connection.execute(
            """SELECT b.*, c.college_code, c.name AS college_name
               FROM import_batches b JOIN colleges c ON c.id=b.college_id
               WHERE b.college_id=? ORDER BY b.created_at DESC""",
            (college_id,),
        ).fetchall()

    def resolve_event_preference(self, preference_id: int, event_id: int) -> None:
        preference = self.connection.execute(
            """SELECT p.id, s.gender FROM participant_event_preferences p
               JOIN students s ON s.id=p.student_id WHERE p.id=?""",
            (preference_id,),
        ).fetchone()
        if preference is None:
            raise ValueError("Imported event choice not found.")
        event = self.connection.execute(
            "SELECT id, gender_category FROM events WHERE id=? AND is_active=1",
            (event_id,),
        ).fetchone()
        if event is None:
            raise ValueError("Select an active official event.")
        if event["gender_category"] in {"Male", "Female"} and event["gender_category"] != preference["gender"]:
            raise ValueError("Selected event gender does not match the participant.")
        self.connection.execute(
            """UPDATE participant_event_preferences
               SET event_id=?, match_status='MATCHED' WHERE id=?""",
            (event_id, preference_id),
        )

    def list_event_preferences(self, student_id: int | None = None, match_status: str | None = None):
        clauses = []
        params: list[Any] = []
        if student_id is not None:
            clauses.append("p.student_id=?")
            params.append(student_id)
        if match_status:
            clauses.append("p.match_status=?")
            params.append(match_status.upper())
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        return self.connection.execute(
            """SELECT p.*, s.pin_number, s.participant_name, s.gender,
                      e.event_name, e.event_code
               FROM participant_event_preferences p
               JOIN students s ON s.id=p.student_id
               LEFT JOIN events e ON e.id=p.event_id""" + where +
            " ORDER BY s.participant_name COLLATE NOCASE, p.source_event_name",
            params,
        ).fetchall()
