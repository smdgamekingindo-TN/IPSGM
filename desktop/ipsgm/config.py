import os
import platform
from pathlib import Path

APP_NAME = "IPSGM Desktop"


def get_data_dir() -> Path:
    override = os.environ.get("IPSGM_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif platform.system() == "Windows":
        path = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / APP_NAME
    elif platform.system() == "Darwin":
        path = Path.home() / "Library/Application Support" / APP_NAME
    else:
        path = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ipsgm-desktop"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_database_path() -> Path:
    return get_data_dir() / "ipsgm.sqlite3"


def get_log_dir() -> Path:
    path = get_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path

