"""System-tray icon and menu."""
from __future__ import annotations

import threading
from typing import Callable


class TrayIcon:
    def __init__(
        self,
        on_open: Callable[[], None],
        on_plan: Callable[[], None],
        on_tasks: Callable[[], None],
        on_progress: Callable[[], None],
        on_exit: Callable[[], None],
    ) -> None:
        self.on_open = on_open
        self.on_plan = on_plan
        self.on_tasks = on_tasks
        self.on_progress = on_progress
        self.on_exit = on_exit
        self.icon = None
        self.thread: threading.Thread | None = None

    @staticmethod
    def _make_image():
        from PIL import Image, ImageDraw

        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((5, 5, 59, 59), radius=13, fill=(37, 99, 235, 255))
        # Simple white dumbbell mark.
        draw.rounded_rectangle((15, 28, 49, 36), radius=3, fill="white")
        draw.rounded_rectangle((12, 21, 20, 43), radius=3, fill="white")
        draw.rounded_rectangle((44, 21, 52, 43), radius=3, fill="white")
        return image

    def start(self) -> None:
        import pystray

        menu = pystray.Menu(
            pystray.MenuItem("Open dashboard", lambda _icon, _item: self.on_open(), default=True),
            pystray.MenuItem("Plan today's availability", lambda _icon, _item: self.on_plan()),
            pystray.MenuItem("Manage tasks", lambda _icon, _item: self.on_tasks()),
            pystray.MenuItem("Progress & history", lambda _icon, _item: self.on_progress()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit", lambda _icon, _item: self.on_exit()),
        )
        self.icon = pystray.Icon("random_reminder", self._make_image(), "Random Reminder", menu)
        self.thread = threading.Thread(target=self.icon.run, name="tray-icon", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass
