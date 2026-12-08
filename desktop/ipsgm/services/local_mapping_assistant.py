from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ipsgm.services.participant_workbook_parser import FIELD_ALIASES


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
            "You map spreadsheet columns to a fixed schema. Return JSON only. "
            "Never invent a column or a target field. If uncertain, use an empty target_field. "
            "Do not infer eligibility or alter source data."
        )
        user_payload = {
            "allowed_target_fields": allowed_fields,
            "columns": payload_columns,
            "required_output": {
                "mappings": [
                    {"index": 0, "target_field": "participant_name", "confidence": 0.9, "reason": "column label and examples"}
                ]
            },
        }
        request_body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
            "temperature": 0,
            "max_tokens": 350,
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

        try:
            message = str(response_data["choices"][0]["message"]["content"]).strip()
            if message.startswith("```"):
                message = message.split("\n", 1)[-1]
                if message.endswith("```"):
                    message = message[:-3].strip()
            decoded = json.loads(message)
            proposed = decoded.get("mappings", [])
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise LocalModelError("The model did not return the expected JSON mapping structure.") from exc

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
        return results
