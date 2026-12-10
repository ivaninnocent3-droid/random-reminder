"""Best-effort Windows toast notifications."""
from __future__ import annotations

import logging
import platform

from config import APP_NAME


def show_windows_toast(title: str, message: str) -> bool:
    """Show a native Windows toast if winotify is installed and available.

    The app also opens its own small Tkinter reminder window, which provides
    reliable Complete / Snooze / Skip actions. The toast is the extra nudge.
    """
    if platform.system() != "Windows":
        return False
    try:
        from winotify import Notification  # type: ignore[import-not-found]

        toast = Notification(app_id=APP_NAME, title=title, msg=message, duration="short")
        toast.show()
        return True
    except Exception:
        logging.exception("Could not display a Windows toast notification")
        return False
