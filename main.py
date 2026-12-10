"""Entry point for Random Reminder (Windows desktop application)."""
from __future__ import annotations

import logging
import platform
import queue
import threading
import tkinter as tk
from datetime import date, datetime
from logging.handlers import RotatingFileHandler
from tkinter import messagebox

from config import APP_NAME, DUE_GRACE_MINUTES, SCHEDULER_POLL_SECONDS
from database import Database
from interface import AvailabilityWindow, DashboardWindow, ReminderWindow, TaskManagerWindow
from notifications import show_windows_toast
from scheduler import BusyPeriod, generate_schedule
from tray import TrayIcon
from single_instance import acquire_single_instance, release_single_instance
from theme import configure_theme


class ReminderApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        configure_theme(self.root)
        self.root.withdraw()
        self.database = Database()
        self.events: queue.Queue[tuple[str, object | None]] = queue.Queue()
        self.stop_event = threading.Event()
        self.setup_window: AvailabilityWindow | None = None
        self.dashboard_window: DashboardWindow | None = None
        self.task_manager_window: TaskManagerWindow | None = None
        self.popup_windows: dict[int, ReminderWindow] = {}

        self.tray = TrayIcon(
            on_open=lambda: self.events.put(("open_dashboard", None)),
            on_plan=lambda: self.events.put(("plan_day", None)),
            on_tasks=lambda: self.events.put(("manage_tasks", None)),
            on_exit=lambda: self.events.put(("exit", None)),
        )
        self.tray.start()

        self.scheduler_thread = threading.Thread(
            target=self._scheduler_loop, name="reminder-scheduler", daemon=True
        )
        self.scheduler_thread.start()
        self.root.after(250, self._process_events)
        self.root.after(400, self._check_daily_setup)

    def _check_daily_setup(self) -> None:
        if self.database.get_plan(date.today()) is None:
            self._show_setup()

    def _show_setup(self) -> None:
        try:
            if self.setup_window is not None and self.setup_window.window.winfo_exists():
                self.setup_window.window.deiconify()
                self.setup_window.window.lift()
                self.setup_window.window.focus_force()
                return
        except tk.TclError:
            pass
        self.setup_window = AvailabilityWindow(self.root, self.database, self._save_plan)

    def _save_plan(
        self,
        day_start: int,
        day_end: int,
        task_count: int,
        min_gap: int,
        busy_periods: list[BusyPeriod] | tuple[BusyPeriod, ...],
    ) -> tuple[int, int]:
        today = date.today()
        tasks = self.database.get_enabled_tasks()
        # Do not create reminders for parts of the day that have already passed.
        now = datetime.now()
        now_minutes = now.hour * 60 + now.minute
        earliest = ((now_minutes + 5 + 4) // 5) * 5  # At least five minutes from now, rounded up.
        effective_start = max(day_start, earliest)
        schedule = []
        if effective_start < day_end:
            schedule = generate_schedule(
                plan_date=today,
                day_start=effective_start,
                day_end=day_end,
                busy_periods=busy_periods,
                tasks=tasks,
                task_count=task_count,
                min_gap_minutes=min_gap,
            )
        self.database.save_day_plan(
            plan_date=today,
            day_start=day_start,
            day_end=day_end,
            task_count=task_count,
            min_gap_minutes=min_gap,
            busy_periods=busy_periods,
            scheduled_tasks=schedule,
        )
        if self.dashboard_window is not None:
            try:
                if self.dashboard_window.window.winfo_exists():
                    self.dashboard_window.refresh()
            except tk.TclError:
                self.dashboard_window = None
        return len(schedule), task_count

    def _show_task_manager(self) -> None:
        try:
            if self.task_manager_window is not None and self.task_manager_window.window.winfo_exists():
                self.task_manager_window.window.deiconify()
                self.task_manager_window.window.lift()
                self.task_manager_window.refresh()
                return
        except tk.TclError:
            pass
        self.task_manager_window = TaskManagerWindow(self.root, self.database)

    def _show_dashboard(self) -> None:
        try:
            if self.dashboard_window is not None and self.dashboard_window.window.winfo_exists():
                self.dashboard_window.window.deiconify()
                self.dashboard_window.window.lift()
                self.dashboard_window.refresh()
                return
        except tk.TclError:
            pass
        self.dashboard_window = DashboardWindow(
            self.root,
            self.database,
            on_action=self._apply_action,
            on_plan=self._show_setup,
        )

    def _show_reminder(self, reminder: dict) -> None:
        reminder_id = int(reminder["id"])
        existing = self.popup_windows.get(reminder_id)
        if existing is not None:
            try:
                if existing.window.winfo_exists():
                    existing.window.lift()
                    return
            except tk.TclError:
                pass
        popup = ReminderWindow(
            self.root,
            reminder,
            on_action=self._apply_action,
            on_close=self._remove_popup,
        )
        self.popup_windows[reminder_id] = popup

    def _remove_popup(self, reminder_id: int) -> None:
        self.popup_windows.pop(reminder_id, None)

    def _apply_action(self, reminder_id: int, action: str) -> None:
        self.database.update_reminder(reminder_id, action)
        popup = self.popup_windows.get(reminder_id)
        if popup is not None:
            popup.close()
        if self.dashboard_window is not None:
            try:
                if self.dashboard_window.window.winfo_exists():
                    self.dashboard_window.refresh()
            except tk.TclError:
                self.dashboard_window = None

    def _scheduler_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                due = self.database.claim_due_reminders(
                    datetime.now(), grace_minutes=DUE_GRACE_MINUTES
                )
                for reminder in due:
                    title = f"Time for: {reminder['name']}"
                    show_windows_toast(title, reminder["description"])
                    self.events.put(("reminder", reminder))
            except Exception:
                logging.exception("The reminder scheduler encountered an error")
            self.stop_event.wait(SCHEDULER_POLL_SECONDS)

    def _process_events(self) -> None:
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "open_dashboard":
                    self._show_dashboard()
                elif event == "plan_day":
                    self._show_setup()
                elif event == "manage_tasks":
                    self._show_task_manager()
                elif event == "reminder" and isinstance(payload, dict):
                    self._show_reminder(payload)
                elif event == "exit":
                    self.shutdown()
                    return
        except queue.Empty:
            pass
        except Exception:
            logging.exception("Could not process an application event")
        try:
            self.root.after(250, self._process_events)
        except tk.TclError:
            pass

    def shutdown(self) -> None:
        self.stop_event.set()
        self.tray.stop()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def run(self) -> None:
        self.root.mainloop()


def configure_logging() -> None:
    from config import get_data_directory

    log_path = get_data_directory() / "app.log"
    handler = RotatingFileHandler(log_path, maxBytes=500_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        handlers=[handler],
        format="%(asctime)s %(levelname)s %(threadName)s: %(message)s",
    )


def main() -> int:
    configure_logging()
    if platform.system() != "Windows":
        print("Random Reminder is designed for Windows. The scheduler tests can still run on other platforms.")
    try:
        if not acquire_single_instance():
            logging.info("Another Random Reminder instance is already running; this launch will exit.")
            return 0
        app = ReminderApp()
        app.run()
        return 0
    except Exception as exc:
        logging.exception("Application failed to start")
        try:
            messagebox.showerror(APP_NAME, f"The app couldn't start:\n\n{exc}\n\nSee app.log in your RandomReminder data folder for details.")
        except Exception:
            print(f"{APP_NAME} failed to start: {exc}")
        return 1
    finally:
        release_single_instance()


if __name__ == "__main__":
    raise SystemExit(main())
