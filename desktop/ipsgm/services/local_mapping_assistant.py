from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ipsgm.services.participant_workbook_parser import FIELD_ALIASES, ParticipantWorkbookParser


class LocalModelError(RuntimeError):
    pass


class LocalMappingAssistant:
    """Optional local llama.cpp-compatible mapping assistant.

    The model receives only column labels and a few sample cell values.
    Its output is treated as suggestions and must be reviewed by an operator.
    """

    def __init__(self, endpoint: str = "http://127.0.0.1:9931/v1/chat/completions", timeout: int = 90):
        self.endpoint = endpoint
        self.timeout = timeout

    def analyze_sheet(self, sheet_name: str, columns: list[dict], sample_rows: list[list], model: str) -> dict:
        """Classify one workbook sheet and map its columns to a supported IPSGM dataset."""
        schemas = {
            "colleges": ["college_code", "name", "district", "student_strength", "contact_person", "contact_phone"],
            "students": ["college_code", "college_name", "pin_number", "participant_name", "gender", "date_of_birth", "year_or_branch", "sports", "games", "mobile", "regular_student", "industrial_training", "industrial_training_in_academic_schedule"],
            "staff": ["college_code", "college_name", "full_name", "staff_code", "gender", "designation", "mobile", "staff_category", "games"],
            "rooms": ["college_code", "college_name", "room_number", "capacity", "room_type"],
            "points": ["college_code", "college_name", "pin_number", "event_name", "score"],
        }
        payload_columns = []
        for column in columns:
            index = int(column["index"])
            samples = []
            for row in sample_rows[:4]:
                if index < len(row):
                    value = row[index]
                    if value is not None and str(value).strip():
                        samples.append(str(value)[:60])
            payload_columns.append({"index": index, "header": str(column.get("header") or ""), "samples": samples})
        request_payload = {
            "sheet_name": str(sheet_name),
            "supported_datasets": schemas,
            "columns": payload_columns,
            "required_output": {
                "dataset_type": "students",
                "confidence": 0.95,
                "mappings": [{"index": 0, "target_field": "participant_name", "confidence": 0.95, "reason": "header and sample values"}],
                "reason": "brief explanation"
            }
        }
        request_body = {
            "model": model,
            "messages": [
                {"role": "system", "content": (
                    "You are an IPSGM Excel workbook analyser. Classify this worksheet as exactly one supported dataset "
                    "(colleges, students, staff, rooms, points) or unknown. Map only columns that genuinely exist. "
                    "Use only fields from the selected dataset schema. Never invent values, columns, or mappings. "
                    "For student, staff, room and points sheets, map a College Name column to college_name whenever present; "
                    "college names are common in IPSGM workbooks and are valid ownership references even without College Code. "
                    "If uncertain, return unknown or an empty mapping. Return one valid JSON object only."
                )},
                {"role": "user", "content": json.dumps(request_payload, ensure_ascii=False)}
            ],
            "temperature": 0,
            "max_tokens": 1100,
        }
        request = Request(self.endpoint, data=json.dumps(request_body).encode("utf-8"),
                          headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                response_data = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:700]
            raise LocalModelError(f"AI server returned HTTP {exc.code}: {detail}") from exc
        except TimeoutError as exc:
            raise LocalModelError(f"AI request timed out after {self.timeout} seconds.") from exc
        except URLError as exc:
            raise LocalModelError(f"Could not connect to {self.endpoint}: {exc.reason}") from exc
        except OSError as exc:
            raise LocalModelError(f"Network error while contacting the AI server: {exc}") from exc
        try:
            message = str(response_data["choices"][0]["message"]["content"]).strip()
            if message.startswith("```"):
                message = message.split("\n", 1)[-1]
                if message.endswith("```"):
                    message = message[:-3].strip()
            if response_data["choices"][0].get("finish_reason") == "length":
                raise json.JSONDecodeError("Model response was truncated", message, len(message))
            decoded = json.loads(message)
            if not isinstance(decoded, dict):
                raise json.JSONDecodeError("Expected JSON object", message, 0)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
            fallback = self._fallback_sheet_analysis(columns)
            fallback["reason"] = "The local model response was not valid JSON; recognized headers were used instead."
            return fallback
        kind = str(decoded.get("dataset_type") or "unknown").casefold().strip()
        if kind not in schemas:
            kind = "unknown"
        valid_indexes = {int(column["index"]) for column in columns}
        allowed = set(schemas.get(kind, []))
        mappings = []
        used_fields = set()
        for item in decoded.get("mappings", []):
            if not isinstance(item, dict):
                continue
            try:
                index = int(item.get("index"))
                field = str(item.get("target_field") or "")
                confidence = max(0.0, min(1.0, float(item.get("confidence", 0))))
            except (TypeError, ValueError):
                continue
            if index not in valid_indexes or field not in allowed or field in used_fields:
                continue
            mappings.append({"index": index, "target_field": field, "confidence": confidence,
                             "reason": str(item.get("reason") or "")[:160]})
            used_fields.add(field)
        try:
            confidence = max(0.0, min(1.0, float(decoded.get("confidence", 0))))
        except (TypeError, ValueError):
            confidence = 0.0

        # Small local models can misclassify sheets. Check headers with a
        # deterministic fallback; never infer or manufacture cell values.
        fallback = self._fallback_sheet_analysis(columns)
        if kind == "unknown" or (fallback["dataset_type"] != "unknown" and len(mappings) < 2):
            kind = fallback["dataset_type"]
            if kind != "unknown":
                mappings = fallback["mappings"]
                confidence = max(confidence, fallback["confidence"])
                reason = "AI result checked against recognized column names"
            else:
                reason = str(decoded.get("reason") or "")
        else:
            reason = str(decoded.get("reason") or "")[:240]
        return {"dataset_type": kind, "confidence": confidence, "mappings": mappings,
                "reason": reason[:240]}

    @staticmethod
    def _fallback_sheet_analysis(columns, dataset_type=None):
        """Map headers deterministically; optionally force a known import type.

        Dedicated import screens already know the target dataset. They must not
        borrow mappings from whichever unrelated dataset happens to score highest.
        """
        import re
        from ipsgm.services.participant_workbook_parser import normalize_header

        aliases = {
            "colleges": {
                "college_code": ("college code", "institution code", "college id", "code"),
                "name": ("college name", "institution", "institute name", "polytechnic name"),
                "district": ("district",), "student_strength": ("student strength", "total strength"),
                "contact_person": ("contact person", "coordinator"),
                "contact_phone": ("contact phone", "coordinator phone"),
            },
            "students": {
                "pin_number": ("pin", "pin no", "pin number", "student pin", "roll number", "roll no", "enrollment no", "enrolment no"),
                "participant_name": ("name", "student name", "participant name", "name of student", "name of the student", "name of candidate", "candidate name", "student"),
                "gender": ("gender", "sex"), "date_of_birth": ("dob", "date of birth", "birth date"),
                "year_or_branch": ("year", "studying year", "branch", "department", "course year"),
                "college_code": ("college code", "institution code", "college id"),
                "college_name": ("college name", "name of college", "institution name", "institute name", "polytechnic name", "college"),
                "sports": ("sports", "sport", "sports events", "sport events"),
                "games": ("games", "game", "games events", "game events"),
                "mobile": ("mobile", "mobile no", "phone", "contact number", "student mobile"),
            },
            "staff": {
                "full_name": ("name", "staff name", "faculty name", "employee name", "full name", "name of staff"),
                "college_code": ("college code", "institution code", "college id"),
                "college_name": ("college name", "name of college", "institution name", "polytechnic name", "college"),
                "staff_code": ("staff code", "employee id", "cfms id"),
                "gender": ("gender", "sex"), "designation": ("designation", "job title", "role"),
                "mobile": ("mobile", "mobile no", "phone"), "staff_category": ("staff category", "employee category", "category"),
                "games": ("games", "game", "games played", "game participation", "staff games", "events"),
            },
            "rooms": {
                "college_code": ("host college code", "college code", "institution code"),
                "college_name": ("host college name", "college name", "name of college", "institution name", "college"),
                "room_number": ("room number", "room no", "room"),
                "capacity": ("capacity", "room limit", "room capacity"),
                "room_type": ("room type", "accommodation type"),
            },
            "points": {
                "college_code": ("college code", "institution code", "college id"),
                "college_name": ("college name", "name of college", "institution name", "polytechnic name", "college"),
                "pin_number": ("participant pin", "pin", "pin number", "student pin"),
                "event_name": ("event", "event name", "game", "discipline"),
                "score": ("score", "points", "numerical score"),
            },
        }
        custom_aliases = ParticipantWorkbookParser().aliases
        for field_map in aliases.values():
            for field, values in list(field_map.items()):
                field_map[field] = tuple(dict.fromkeys((*values, *custom_aliases.get(field, ()))))

        def map_dataset(kind):
            mapping = []
            used_fields = set()
            for column in columns:
                index = int(column["index"])
                header = normalize_header(column.get("header"))
                if not header:
                    continue
                matches = []
                for field, values in aliases[kind].items():
                    if field in used_fields:
                        continue
                    for alias in values:
                        candidate = normalize_header(alias)
                        if not candidate:
                            continue
                        if header == candidate:
                            matches.append((3, len(candidate), field))
                        elif re.search(rf"(?<!\w){re.escape(candidate)}(?!\w)", header):
                            matches.append((2, len(candidate), field))
                if matches:
                    _rank, _length, field = max(matches)
                    mapping.append({
                        "index": index, "target_field": field,
                        "confidence": 1.0 if _rank == 3 else 0.86,
                        "reason": "recognized column header",
                    })
                    used_fields.add(field)
            return mapping

        if dataset_type in aliases:
            mappings = map_dataset(dataset_type)
            required = {
                "colleges": {"college_code", "name"},
                "students": {"pin_number", "participant_name"},
                "staff": {"full_name", "staff_code"},
                "rooms": {"room_number", "capacity"},
                "points": {"pin_number", "event_name", "score"},
            }[dataset_type]
            mapped = {item["target_field"] for item in mappings}
            confidence = len(mapped & required) / len(required)
            return {
                "dataset_type": dataset_type, "confidence": confidence,
                "mappings": mappings,
                "reason": "Deterministic header matching for the selected import type.",
            }

        required = {
            "colleges": {"college_code", "name"},
            "students": {"pin_number", "participant_name"},
            "staff": {"full_name"},
            "rooms": {"room_number", "capacity"},
            "points": {"pin_number", "event_name", "score"},
        }
        candidates = {kind: map_dataset(kind) for kind in aliases}
        scores = {}
        for kind, mappings in candidates.items():
            mapped = {item["target_field"] for item in mappings}
            scores[kind] = len(mapped & required[kind]) / len(required[kind])
            if kind in {"staff", "rooms", "points"} and not ({"college_code", "college_name"} & mapped):
                scores[kind] = 0.0
        best = max(scores, key=scores.get)
        if scores[best] < 0.66:
            return {"dataset_type": "unknown", "confidence": 0.0, "mappings": []}
        return {"dataset_type": best, "confidence": scores[best], "mappings": candidates[best]}

    def suggest(self, columns: list[dict], sample_rows: list[list], model: str) -> list[dict]:
        allowed_fields = list(FIELD_ALIASES)
        payload_columns = []
        for column in columns:
            index = int(column["index"])
            samples = []
            for row in sample_rows[:5]:
                if index < len(row):
                    value = row[index]
                    if value is not None and str(value).strip():
                        samples.append(str(value)[:80])
            payload_columns.append({
                "index": index,
                "header": str(column.get("header") or ""),
                "samples": samples,
            })

        system_prompt = (
            "Map each spreadsheet column to the closest field in the allowed list. "
            "Return ONLY compact JSON in this exact shape: "
            '{"mappings":[{"index":0,"target_field":"pin_number","confidence":0.95,"reason":"PIN header"}]}. '
            "Do not repeat the input, allowed fields, headers, or sample values. "
            "Use only supplied indexes and allowed field names. Skip uncertain columns."
        )
        user_payload = {
            "allowed_target_fields": allowed_fields,
            "columns": payload_columns,
        }
        request_body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
            "temperature": 0,
            "max_tokens": 700,
        }
        request = Request(
            self.endpoint,
            data=json.dumps(request_body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                response_data = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:700]
            except Exception:
                detail = str(exc)
            raise LocalModelError(
                f"AI server returned HTTP {exc.code}. Check the selected model and API compatibility. {detail}"
            ) from exc
        except TimeoutError as exc:
            raise LocalModelError(
                f"AI request timed out after {self.timeout} seconds. The server may be busy; increase the timeout or use a smaller model."
            ) from exc
        except URLError as exc:
            raise LocalModelError(
                f"Could not connect to {self.endpoint}. Check that LM Studio's local server is running, the IP address is reachable, and the port is allowed by the firewall. Details: {exc.reason}"
            ) from exc
        except OSError as exc:
            raise LocalModelError(f"Network error while contacting the AI server: {exc}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise LocalModelError("The local model server returned an unreadable response.") from exc

        # Small local models sometimes echo the prompt or hit their output-token
        # limit. Fall back to the workbook parser's deterministic header matcher.
        choice = (response_data.get("choices") or [{}])[0]
        finish_reason = choice.get("finish_reason")
        try:
            message = str(choice["message"]["content"]).strip()
            if message.startswith("```"):
                message = message.split("\n", 1)[-1]
                if message.endswith("```"):
                    message = message[:-3].strip()
            decoded = json.loads(message)
            proposed = decoded.get("mappings", [])
            if not isinstance(proposed, list) or not proposed:
                raise ValueError("No mapping suggestions were returned.")
            if finish_reason == "length":
                raise ValueError("The model response was truncated by its token limit.")
        except (KeyError, IndexError, TypeError, json.JSONDecodeError, ValueError):
            return self._fallback_participant_mappings(columns)

        valid_indexes = {int(column["index"]) for column in columns}
        results = []
        for item in proposed:
            if not isinstance(item, dict):
                continue
            try:
                index = int(item.get("index"))
                field = str(item.get("target_field") or "")
                confidence = float(item.get("confidence", 0))
            except (TypeError, ValueError):
                continue
            if index not in valid_indexes or field not in allowed_fields:
                continue
            results.append({
                "index": index,
                "target_field": field,
                "confidence": max(0.0, min(1.0, confidence)),
                "reason": str(item.get("reason") or "")[:180],
            })
        return results or self._fallback_participant_mappings(columns)

    @staticmethod
    def _fallback_participant_mappings(columns):
        """Use the parser's tested header aliases when AI output is unusable."""
        from ipsgm.services.participant_workbook_parser import ParticipantWorkbookParser

        headers = [str(column.get("header") or "") for column in columns]
        detected = ParticipantWorkbookParser().suggest_mappings(headers)
        index_by_header = {}
        for column in columns:
            index_by_header.setdefault(str(column.get("header") or ""), int(column["index"]))
        return [
            {
                "index": index_by_header[item.source_header],
                "target_field": item.target_field,
                "confidence": float(item.confidence),
                "reason": f"Automatic header match ({item.method}); AI response was unavailable or incomplete.",
            }
            for item in detected
            if item.source_header in index_by_header
        ]
