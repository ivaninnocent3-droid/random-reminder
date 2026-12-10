"""Shared application configuration."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Random Reminder"
DEFAULT_DAY_START = 8 * 60
DEFAULT_DAY_END = 22 * 60
DEFAULT_TASK_COUNT = 4
DEFAULT_MIN_GAP_MINUTES = 60
SNOOZE_MINUTES = 15
DUE_GRACE_MINUTES = 25
SCHEDULER_POLL_SECONDS = 5


def get_data_directory() -> Path:
    """Return a writable per-user data directory."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
    else:
        base = os.environ.get("XDG_DATA_HOME")
        root = Path(base) if base else Path.home() / ".local" / "share"

    path = root / "RandomReminder"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_database_path() -> Path:
    return get_data_directory() / "reminders.db"
