"""SQLite persistence for daily plans, task templates and reminders."""
from __future__ import annotations

import math
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator, Sequence

from config import get_database_path
from scheduler import BusyPeriod, ScheduledTask
from tasks import DEFAULT_TASKS, Task


class Database:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else get_database_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialise()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Provide a transaction-scoped connection and always release its file handle.

        sqlite3.Connection's own context manager commits or rolls back, but does
        not close the connection. Explicitly closing it is important on Windows,
        where an open SQLite handle prevents temporary database files from being
        deleted after tests finish.
        """
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialise(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS daily_plans (
                    plan_date TEXT PRIMARY KEY,
                    day_start INTEGER NOT NULL,
                    day_end INTEGER NOT NULL,
                    task_count INTEGER NOT NULL,
                    min_gap_minutes INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS busy_periods (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_date TEXT NOT NULL,
                    start_minute INTEGER NOT NULL,
                    end_minute INTEGER NOT NULL,
                    label TEXT NOT NULL DEFAULT 'Busy',
                    FOREIGN KEY(plan_date) REFERENCES daily_plans(plan_date) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS task_templates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    category TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL,
                    weight REAL NOT NULL DEFAULT 1.0,
                    tracking_unit TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_date TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL,
                    template_id INTEGER,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    category TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL,
                    tracking_unit TEXT NOT NULL DEFAULT '',
                    result_value REAL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    snoozed_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    last_notified_at TEXT,
                    FOREIGN KEY(plan_date) REFERENCES daily_plans(plan_date) ON DELETE CASCADE,
                    FOREIGN KEY(template_id) REFERENCES task_templates(id) ON DELETE SET NULL
                );

                CREATE INDEX IF NOT EXISTS idx_reminders_due
                    ON reminders(status, scheduled_at);
                CREATE INDEX IF NOT EXISTS idx_reminders_date
                    ON reminders(plan_date, scheduled_at);
                """
            )
            # Add new tracking columns to databases created by earlier versions.
            task_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(task_templates)").fetchall()
            }
            task_tracking_was_added = "tracking_unit" not in task_columns
            if task_tracking_was_added:
                connection.execute(
                    "ALTER TABLE task_templates ADD COLUMN tracking_unit TEXT NOT NULL DEFAULT ''"
                )
                # Give the built-in activities sensible defaults on upgrade. Custom tasks
                # remain untracked until the user chooses a metric in Task Manager.
                connection.executemany(
                    "UPDATE task_templates SET tracking_unit=? WHERE name=? AND tracking_unit=''",
                    [
                        ("reps", "Pull-ups"),
                        ("reps", "Press-ups"),
                        ("reps", "Bodyweight squats"),
                        ("seconds", "Plank"),
                        ("minutes", "Mobility break"),
                        ("minutes", "Short walk"),
                        ("minutes", "Read"),
                        ("minutes", "Learn something"),
                        ("minutes", "Tidy one small area"),
                        ("glasses", "Drink some water"),
                    ],
                )

            reminder_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(reminders)").fetchall()
            }
            if "tracking_unit" not in reminder_columns:
                connection.execute(
                    "ALTER TABLE reminders ADD COLUMN tracking_unit TEXT NOT NULL DEFAULT ''"
                )
                # Preserve the correct result prompt for reminders already scheduled
                # before upgrading the app.
                connection.execute(
                    """UPDATE reminders
                       SET tracking_unit = COALESCE(
                           (SELECT tracking_unit FROM task_templates
                            WHERE task_templates.id = reminders.template_id), ''
                       )
                       WHERE tracking_unit = ''"""
                )
            if "result_value" not in reminder_columns:
                connection.execute("ALTER TABLE reminders ADD COLUMN result_value REAL")

            existing = connection.execute("SELECT COUNT(*) FROM task_templates").fetchone()[0]
            if existing == 0:
                connection.executemany(
                    """INSERT INTO task_templates
                       (name, description, category, duration_minutes, weight, tracking_unit, enabled)
                       VALUES (?, ?, ?, ?, ?, ?, 1)""",
                    [
                        (task.name, task.description, task.category, task.duration_minutes,
                         task.weight, task.tracking_unit)
                        for task in DEFAULT_TASKS
                    ],
                )

    @staticmethod
    def _date_text(value: date) -> str:
        return value.isoformat()

    def get_plan(self, plan_date: date) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM daily_plans WHERE plan_date = ?", (self._date_text(plan_date),)
            ).fetchone()
            return dict(row) if row else None

    def get_busy_periods(self, plan_date: date) -> list[BusyPeriod]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT start_minute, end_minute, label FROM busy_periods
                   WHERE plan_date = ? ORDER BY start_minute""",
                (self._date_text(plan_date),),
            ).fetchall()
        return [BusyPeriod(row["start_minute"], row["end_minute"], row["label"]) for row in rows]

    def get_enabled_tasks(self) -> list[Task]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT id, name, description, category, duration_minutes, weight, tracking_unit
                   FROM task_templates WHERE enabled = 1 ORDER BY id"""
            ).fetchall()
        return [
            Task(
                id=row["id"],
                name=row["name"],
                description=row["description"],
                category=row["category"],
                duration_minutes=row["duration_minutes"],
                weight=row["weight"],
                tracking_unit=row["tracking_unit"],
            )
            for row in rows
        ]

    def get_all_tasks(self) -> list[dict]:
        """Return every task template, including disabled tasks."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT id, name, description, category, duration_minutes, weight,
                          tracking_unit, enabled
                   FROM task_templates ORDER BY category COLLATE NOCASE, name COLLATE NOCASE"""
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _validate_task_fields(
        name: str, description: str, category: str, duration_minutes: int,
        weight: float, tracking_unit: str = ""
    ) -> tuple[str, str, str, int, float, str]:
        name = name.strip()
        description = description.strip()
        category = category.strip()
        tracking_unit = tracking_unit.strip().lower()
        if not name:
            raise ValueError("Enter a task name.")
        if len(name) > 80:
            raise ValueError("Task names must be 80 characters or fewer.")
        if not description:
            raise ValueError("Enter a short task description.")
        if len(description) > 500:
            raise ValueError("Task descriptions must be 500 characters or fewer.")
        if not category:
            raise ValueError("Enter a category, such as Exercise or Learning.")
        if len(category) > 40:
            raise ValueError("Categories must be 40 characters or fewer.")
        try:
            duration = int(duration_minutes)
            selection_weight = float(weight)
        except (TypeError, ValueError):
            raise ValueError("Duration and selection weight must be numbers.") from None
        if not 1 <= duration <= 180:
            raise ValueError("Task duration must be between 1 and 180 minutes.")
        if not 0.1 <= selection_weight <= 5.0:
            raise ValueError("Selection weight must be between 0.1 and 5.0.")
        if len(tracking_unit) > 24:
            raise ValueError("Tracking units must be 24 characters or fewer.")
        if any(not (character.isalnum() or character in " -_./") for character in tracking_unit):
            raise ValueError("Tracking units can contain letters, numbers, spaces, hyphens, underscores, dots or slashes.")
        return name, description, category, duration, selection_weight, tracking_unit

    def add_task(
        self,
        name: str,
        description: str,
        category: str,
        duration_minutes: int,
        weight: float = 1.0,
        tracking_unit: str = "",
    ) -> int:
        """Create an enabled task template and return its database ID."""
        fields = self._validate_task_fields(name, description, category, duration_minutes, weight, tracking_unit)
        with self._connect() as connection:
            cursor = connection.execute(
                """INSERT INTO task_templates
                   (name, description, category, duration_minutes, weight, tracking_unit, enabled)
                   VALUES (?, ?, ?, ?, ?, ?, 1)""",
                fields,
            )
            return int(cursor.lastrowid)

    def update_task(
        self,
        task_id: int,
        name: str,
        description: str,
        category: str,
        duration_minutes: int,
        weight: float,
        tracking_unit: str = "",
    ) -> None:
        """Update a task template without altering reminders already generated."""
        fields = self._validate_task_fields(
            name, description, category, duration_minutes, weight, tracking_unit
        )
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE task_templates
                   SET name=?, description=?, category=?, duration_minutes=?, weight=?, tracking_unit=?
                   WHERE id=?""",
                (*fields, int(task_id)),
            )
            if cursor.rowcount == 0:
                raise KeyError(f"Task {task_id} does not exist.")

    def set_task_enabled(self, task_id: int, enabled: bool) -> None:
        """Enable or disable a task, keeping at least one task enabled."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT enabled FROM task_templates WHERE id=?", (int(task_id),)
            ).fetchone()
            if row is None:
                raise KeyError(f"Task {task_id} does not exist.")
            if not enabled and row["enabled"]:
                enabled_count = connection.execute(
                    "SELECT COUNT(*) FROM task_templates WHERE enabled=1"
                ).fetchone()[0]
                if enabled_count <= 1:
                    raise ValueError("At least one task must remain enabled.")
            connection.execute(
                "UPDATE task_templates SET enabled=? WHERE id=?",
                (1 if enabled else 0, int(task_id)),
            )

    def delete_task(self, task_id: int) -> None:
        """Delete a task template; past and already scheduled reminders are retained."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT enabled FROM task_templates WHERE id=?", (int(task_id),)
            ).fetchone()
            if row is None:
                raise KeyError(f"Task {task_id} does not exist.")
            if row["enabled"]:
                enabled_count = connection.execute(
                    "SELECT COUNT(*) FROM task_templates WHERE enabled=1"
                ).fetchone()[0]
                if enabled_count <= 1:
                    raise ValueError("At least one task must remain enabled.")
            connection.execute("DELETE FROM task_templates WHERE id=?", (int(task_id),))

    def save_day_plan(
        self,
        plan_date: date,
        day_start: int,
        day_end: int,
        task_count: int,
        min_gap_minutes: int,
        busy_periods: Sequence[BusyPeriod],
        scheduled_tasks: Sequence[ScheduledTask],
    ) -> None:
        date_text = self._date_text(plan_date)
        now_text = datetime.now().isoformat(timespec="seconds")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO daily_plans
                   (plan_date, day_start, day_end, task_count, min_gap_minutes, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(plan_date) DO UPDATE SET
                       day_start=excluded.day_start,
                       day_end=excluded.day_end,
                       task_count=excluded.task_count,
                       min_gap_minutes=excluded.min_gap_minutes,
                       created_at=excluded.created_at""",
                (date_text, day_start, day_end, task_count, min_gap_minutes, now_text),
            )
            connection.execute("DELETE FROM busy_periods WHERE plan_date = ?", (date_text,))
            connection.execute("DELETE FROM reminders WHERE plan_date = ?", (date_text,))
            connection.executemany(
                """INSERT INTO busy_periods (plan_date, start_minute, end_minute, label)
                   VALUES (?, ?, ?, ?)""",
                [(date_text, item.start_minute, item.end_minute, item.label) for item in busy_periods],
            )
            connection.executemany(
                """INSERT INTO reminders
                   (plan_date, scheduled_at, template_id, name, description, category,
                    duration_minutes, tracking_unit, status, snoozed_count, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)""",
                [
                    (
                        date_text,
                        item.scheduled_at.isoformat(timespec="seconds"),
                        item.task.id,
                        item.task.name,
                        item.task.description,
                        item.task.category,
                        item.task.duration_minutes,
                        item.task.tracking_unit,
                        now_text,
                    )
                    for item in scheduled_tasks
                ],
            )

    def get_reminders(self, plan_date: date) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT * FROM reminders WHERE plan_date = ?
                   ORDER BY scheduled_at, id""",
                (self._date_text(plan_date),),
            ).fetchall()
        return [dict(row) for row in rows]

    def claim_due_reminders(
        self, now: datetime, grace_minutes: int = 25
    ) -> list[dict]:
        """Atomically mark due reminders as notified, or stale reminders as missed."""
        cutoff = now - timedelta(minutes=grace_minutes)
        now_text = now.isoformat(timespec="seconds")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """UPDATE reminders SET status = 'missed'
                   WHERE status = 'pending' AND scheduled_at < ?""",
                (cutoff.isoformat(timespec="seconds"),),
            )
            rows = connection.execute(
                """SELECT * FROM reminders
                   WHERE status = 'pending' AND scheduled_at <= ?
                   ORDER BY scheduled_at, id""",
                (now_text,),
            ).fetchall()
            if rows:
                connection.executemany(
                    """UPDATE reminders SET status = 'notified', last_notified_at = ?
                       WHERE id = ? AND status = 'pending'""",
                    [(now_text, row["id"]) for row in rows],
                )
        return [dict(row) for row in rows]

    def update_reminder(
        self,
        reminder_id: int,
        action: str,
        now: datetime | None = None,
        snooze_minutes: int = 15,
        result_value: float | None = None,
    ) -> None:
        now = now or datetime.now()
        if action == "complete" and result_value is not None:
            try:
                result_value = float(result_value)
            except (TypeError, ValueError):
                raise ValueError("A recorded result must be a non-negative number.") from None
            if not math.isfinite(result_value) or result_value < 0:
                raise ValueError("A recorded result must be a non-negative number.")
        now_text = now.isoformat(timespec="seconds")
        with self._connect() as connection:
            if action == "complete":
                connection.execute(
                    """UPDATE reminders SET status='completed', completed_at=?, result_value=?
                       WHERE id=? AND status IN ('pending', 'notified')""",
                    (now_text, result_value, reminder_id),
                )
            elif action == "skip":
                connection.execute(
                    """UPDATE reminders SET status='skipped'
                       WHERE id=? AND status IN ('pending', 'notified')""",
                    (reminder_id,),
                )
            elif action == "snooze":
                scheduled = (now + timedelta(minutes=snooze_minutes)).isoformat(timespec="seconds")
                connection.execute(
                    """UPDATE reminders SET status='pending', scheduled_at=?, snoozed_count=snoozed_count+1
                       WHERE id=? AND status IN ('pending', 'notified')""",
                    (scheduled, reminder_id),
                )
            else:
                raise ValueError(f"Unknown reminder action: {action}")

    def get_reminder(self, reminder_id: int) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM reminders WHERE id=?", (int(reminder_id),)
            ).fetchone()
        return dict(row) if row else None

    def get_tracked_task_summaries(self) -> list[dict]:
        """Return performance summaries for tracked tasks with recorded results."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT name, category, tracking_unit,
                          COUNT(*) AS sessions,
                          SUM(result_value) AS total_value,
                          AVG(result_value) AS average_value,
                          MAX(result_value) AS best_value,
                          MAX(completed_at) AS last_completed_at
                   FROM reminders
                   WHERE status='completed' AND result_value IS NOT NULL AND tracking_unit <> ''
                   GROUP BY name, category, tracking_unit
                   ORDER BY name COLLATE NOCASE"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get_task_result_history(self, name: str, tracking_unit: str) -> list[dict]:
        """Return recorded results for one task, newest first."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT plan_date, scheduled_at, completed_at, result_value,
                          tracking_unit, category
                   FROM reminders
                   WHERE name=? AND tracking_unit=? AND status='completed'
                     AND result_value IS NOT NULL
                   ORDER BY completed_at DESC, id DESC LIMIT 100""",
                (name, tracking_unit),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_daily_counts(self, plan_date: date) -> dict[str, int]:
        counts = {"total": 0, "completed": 0, "skipped": 0, "missed": 0, "pending": 0, "notified": 0}
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT status, COUNT(*) AS amount FROM reminders
                   WHERE plan_date = ? GROUP BY status""",
                (self._date_text(plan_date),),
            ).fetchall()
        for row in rows:
            counts[row["status"]] = row["amount"]
            counts["total"] += row["amount"]
        return counts
