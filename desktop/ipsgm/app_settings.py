"""Persistent desktop preferences shared by the Qt UI and domain services."""
from __future__ import annotations
import json
import os
from pathlib import Path
from typing import Any
from ipsgm.config import get_data_dir

DEFAULT_SETTINGS: dict[str, Any] = {"meet_year": 2026, "theme": "light"}

def settings_path() -> Path:
    return get_data_dir() / "settings.json"

def load_app_settings() -> dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    try:
        raw = json.loads(settings_path().read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            year = int(raw.get("meet_year", settings["meet_year"]))
            if 2000 <= year <= 2100:
                settings["meet_year"] = year
            theme = str(raw.get("theme", settings["theme"])).lower()
            if theme in {"light", "dark"}:
                settings["theme"] = theme
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return settings

def save_app_settings(*, meet_year: int | None = None, theme: str | None = None) -> dict[str, Any]:
    settings = load_app_settings()
    if meet_year is not None:
        year = int(meet_year)
        if not 2000 <= year <= 2100:
            raise ValueError("IPSGM year must be between 2000 and 2100.")
        settings["meet_year"] = year
    if theme is not None:
        normalized = str(theme).lower()
        if normalized not in {"light", "dark"}:
            raise ValueError("Theme must be light or dark.")
        settings["theme"] = normalized
    path = settings_path()
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return settings

def get_current_meet_year() -> int:
    return int(load_app_settings()["meet_year"])
