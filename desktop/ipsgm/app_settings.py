"""Persistent desktop preferences shared by the Qt UI and domain services."""
from __future__ import annotations
import json
import os
from pathlib import Path
from typing import Any
from ipsgm.config import get_data_dir

DEFAULT_SETTINGS: dict[str, Any] = {"meet_level": "Regional", "meet_year": 2026, "theme": "light", "animations": True}

def settings_path() -> Path:
    return get_data_dir() / "settings.json"

def load_app_settings() -> dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    try:
        raw = json.loads(settings_path().read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            if raw.get("meet_level") in ("Regional", "State"):
                settings["meet_level"] = raw["meet_level"]
            year = int(raw.get("meet_year", settings["meet_year"]))
            if 2000 <= year <= 2100:
                settings["meet_year"] = year
            if isinstance(raw.get("animations"), bool):
                settings["animations"] = raw["animations"]
            theme = str(raw.get("theme", settings["theme"])).lower()
            if theme in {"light", "dark"}:
                settings["theme"] = theme
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return settings

def save_app_settings(*, meet_level: str | None = None, meet_year: int | None = None, theme: str | None = None,
                      animations: bool | None = None) -> dict[str, Any]:
    settings = load_app_settings()
    if meet_level is not None:
        if meet_level not in ("Regional", "State"):
            raise ValueError("Select a valid IPSGM level.")
        settings["meet_level"] = meet_level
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
    if animations is not None:
        settings["animations"] = animations
    path = settings_path()
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return settings

def get_current_meet_year() -> int:
    return int(load_app_settings()["meet_year"])


def meet_level() -> str:
    return load_app_settings()["meet_level"]
