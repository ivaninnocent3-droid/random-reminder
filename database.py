"""SQLite persistence for daily plans, task templates and reminders."""
from __future__ import annotations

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
            existing = connection.execute("SELECT COUNT(*) FROM task_templates").fetchone()[0]
            if existing == 0:
                connection.executemany(
                    """INSERT INTO task_templates
                       (name, description, category, duration_minutes, weight, enabled)
                       VALUES (?, ?, ?, ?, ?, 1)""",
                    [
                        (task.name, task.description, task.category, task.duration_minutes, task.weight)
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
                """SELECT id, name, description, category, duration_minutes, weight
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
            )
            for row in rows
        ]

    def get_all_tasks(self) -> list[dict]:
        """Return every task template, including disabled tasks."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT id, name, description, category, duration_minutes, weight, enabled
                   FROM task_templates ORDER BY category COLLATE NOCASE, name COLLATE NOCASE"""
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _validate_task_fields(
        name: str, description: str, category: str, duration_minutes: int, weight: float
    ) -> tuple[str, str, str, int, float]:
        name = name.strip()
        description = description.strip()
        category = category.strip()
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
        return name, description, category, duration, selection_weight

    def add_task(
        self,
        name: str,
        description: str,
        category: str,
        duration_minutes: int,
        weight: float = 1.0,
    ) -> int:
        """Create an enabled task template and return its database ID."""
        fields = self._validate_task_fields(name, description, category, duration_minutes, weight)
        with self._connect() as connection:
            cursor = connection.execute(
                """INSERT INTO task_templates
                   (name, description, category, duration_minutes, weight, enabled)
                   VALUES (?, ?, ?, ?, ?, 1)""",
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
    ) -> None:
        """Update a task template without altering reminders already generated."""
        fields = self._validate_task_fields(name, description, category, duration_minutes, weight)
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE task_templates
                   SET name=?, description=?, category=?, duration_minutes=?, weight=?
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
                    duration_minutes, status, snoozed_count, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)""",
                [
                    (
                        date_text,
                        item.scheduled_at.isoformat(timespec="seconds"),
                        item.task.id,
                        item.task.name,
                        item.task.description,
                        item.task.category,
                        item.task.duration_minutes,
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

    def update_reminder(self, reminder_id: int, action: str, now: datetime | None = None, snooze_minutes: int = 15) -> None:
        now = now or datetime.now()
        now_text = now.isoformat(timespec="seconds")
        with self._connect() as connection:
            if action == "complete":
                connection.execute(
                    """UPDATE reminders SET status='completed', completed_at=?
                       WHERE id=? AND status IN ('pending', 'notified')""",
                    (now_text, reminder_id),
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
