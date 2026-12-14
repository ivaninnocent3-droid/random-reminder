"""SQLite persistence for daily plans, task templates and reminders."""
from __future__ import annotations

import random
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
                    recovery_group TEXT NOT NULL DEFAULT '',
                    recovery_hours REAL NOT NULL DEFAULT 0,
                    priority INTEGER NOT NULL DEFAULT 100,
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
                    recovery_group TEXT NOT NULL DEFAULT '',
                    recovery_hours REAL NOT NULL DEFAULT 0,
                    result_value REAL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    snoozed_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    last_notified_at TEXT,
                    FOREIGN KEY(plan_date) REFERENCES daily_plans(plan_date) ON DELETE CASCADE,
                    FOREIGN KEY(template_id) REFERENCES task_templates(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS activity_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reminder_id INTEGER UNIQUE,
                    task_template_id INTEGER,
                    task_name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    tracking_unit TEXT NOT NULL,
                    recovery_group TEXT NOT NULL DEFAULT '',
                    recovery_hours REAL NOT NULL DEFAULT 0,
                    result_value REAL NOT NULL,
                    completed_at TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'reminder',
                    FOREIGN KEY(reminder_id) REFERENCES reminders(id) ON DELETE CASCADE,
                    FOREIGN KEY(task_template_id) REFERENCES task_templates(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS task_goals (
                    task_template_id INTEGER PRIMARY KEY,
                    goal_type TEXT NOT NULL,
                    target_value REAL NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(task_template_id) REFERENCES task_templates(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_sessions_task_date
                    ON activity_sessions(task_template_id, completed_at);
                CREATE INDEX IF NOT EXISTS idx_sessions_name_unit
                    ON activity_sessions(task_name, tracking_unit, completed_at);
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

            task_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(task_templates)").fetchall()
            }
            if "recovery_group" not in task_columns:
                connection.execute("ALTER TABLE task_templates ADD COLUMN recovery_group TEXT NOT NULL DEFAULT ''")
            if "recovery_hours" not in task_columns:
                connection.execute("ALTER TABLE task_templates ADD COLUMN recovery_hours REAL NOT NULL DEFAULT 0")
                # Sensible defaults for the built-in exercises. These can be changed per task.
                connection.executemany(
                    "UPDATE task_templates SET recovery_group=?, recovery_hours=? WHERE name=? AND recovery_group=''",
                    [
                        ("upper body", 8.0, "Pull-ups"),
                        ("upper body", 8.0, "Press-ups"),
                        ("lower body", 8.0, "Bodyweight squats"),
                        ("core", 4.0, "Plank"),
                    ],
                )

            task_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(task_templates)").fetchall()
            }
            if "priority" not in task_columns:
                connection.execute("ALTER TABLE task_templates ADD COLUMN priority INTEGER NOT NULL DEFAULT 100")
                # Preserve a predictable initial order for existing task lists.
                ordered_ids = connection.execute(
                    "SELECT id FROM task_templates ORDER BY id"
                ).fetchall()
                connection.executemany(
                    "UPDATE task_templates SET priority=? WHERE id=?",
                    [(index * 100, row["id"]) for index, row in enumerate(ordered_ids, start=1)],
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
            if "recovery_group" not in reminder_columns:
                connection.execute("ALTER TABLE reminders ADD COLUMN recovery_group TEXT NOT NULL DEFAULT ''")
                connection.execute(
                    """UPDATE reminders SET recovery_group = COALESCE(
                           (SELECT recovery_group FROM task_templates WHERE task_templates.id=reminders.template_id), ''
                       ) WHERE recovery_group=''"""
                )
            if "recovery_hours" not in reminder_columns:
                connection.execute("ALTER TABLE reminders ADD COLUMN recovery_hours REAL NOT NULL DEFAULT 0")
                connection.execute(
                    """UPDATE reminders SET recovery_hours = COALESCE(
                           (SELECT recovery_hours FROM task_templates WHERE task_templates.id=reminders.template_id), 0
                       ) WHERE recovery_hours=0"""
                )

            # Import results recorded by the previous version into the standalone
            # session table. INSERT OR IGNORE makes this safe to run on every launch.
            connection.execute(
                """INSERT OR IGNORE INTO activity_sessions
                   (reminder_id, task_template_id, task_name, category, tracking_unit,
                    recovery_group, recovery_hours, result_value, completed_at, notes, source)
                   SELECT id, template_id, name, category, tracking_unit, recovery_group,
                          recovery_hours, result_value, COALESCE(completed_at, scheduled_at), '', 'reminder'
                   FROM reminders
                   WHERE status='completed' AND result_value IS NOT NULL AND tracking_unit <> ''"""
            )

            existing = connection.execute("SELECT COUNT(*) FROM task_templates").fetchone()[0]
            if existing == 0:
                connection.executemany(
                    """INSERT INTO task_templates
                       (name, description, category, duration_minutes, weight, tracking_unit,
                        recovery_group, recovery_hours, priority, enabled)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                    [
                        (task.name, task.description, task.category, task.duration_minutes,
                         task.weight, task.tracking_unit, task.recovery_group, task.recovery_hours,
                         index * 100)
                        for index, task in enumerate(DEFAULT_TASKS, start=1)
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
                """SELECT id, name, description, category, duration_minutes, weight, tracking_unit,
                          recovery_group, recovery_hours, priority
                   FROM task_templates WHERE enabled = 1 ORDER BY priority, id"""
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
                recovery_group=row["recovery_group"],
                recovery_hours=row["recovery_hours"],
                priority=row["priority"],
            )
            for row in rows
        ]

    def get_all_tasks(self) -> list[dict]:
        """Return every task template, including disabled tasks."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT id, name, description, category, duration_minutes, weight,
                          tracking_unit, recovery_group, recovery_hours, priority, enabled
                   FROM task_templates ORDER BY priority, id"""
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _validate_task_fields(
        name: str, description: str, category: str, duration_minutes: int,
        weight: float, tracking_unit: str = "", recovery_group: str = "", recovery_hours: float = 0.0
    ) -> tuple[str, str, str, int, float, str, str, float]:
        name = name.strip()
        description = description.strip()
        category = category.strip()
        tracking_unit = tracking_unit.strip().lower()
        recovery_group = recovery_group.strip().lower()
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
        if len(recovery_group) > 40:
            raise ValueError("Recovery groups must be 40 characters or fewer.")
        if any(not (character.isalnum() or character in " -_./") for character in recovery_group):
            raise ValueError("Recovery groups can contain letters, numbers, spaces, hyphens, underscores, dots or slashes.")
        try:
            recovery = float(recovery_hours)
        except (TypeError, ValueError):
            raise ValueError("Recovery hours must be a number.") from None
        if not math.isfinite(recovery) or not 0 <= recovery <= 168:
            raise ValueError("Recovery hours must be between 0 and 168.")
        if recovery > 0 and not recovery_group:
            raise ValueError("Enter a recovery group when using a recovery period.")
        return name, description, category, duration, selection_weight, tracking_unit, recovery_group, recovery

    def add_task(
        self,
        name: str,
        description: str,
        category: str,
        duration_minutes: int,
        weight: float = 1.0,
        tracking_unit: str = "",
        recovery_group: str = "",
        recovery_hours: float = 0.0,
    ) -> int:
        """Create an enabled task template and return its database ID."""
        fields = self._validate_task_fields(
            name, description, category, duration_minutes, weight, tracking_unit,
            recovery_group, recovery_hours
        )
        with self._connect() as connection:
            cursor = connection.execute(
                """INSERT INTO task_templates
                   (name, description, category, duration_minutes, weight, tracking_unit,
                    recovery_group, recovery_hours, priority, enabled)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?,
                           (SELECT COALESCE(MAX(priority), 0) + 100 FROM task_templates), 1)""",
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
        recovery_group: str = "",
        recovery_hours: float = 0.0,
    ) -> None:
        """Update a task template without altering reminders already generated."""
        fields = self._validate_task_fields(
            name, description, category, duration_minutes, weight, tracking_unit,
            recovery_group, recovery_hours
        )
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE task_templates
                   SET name=?, description=?, category=?, duration_minutes=?, weight=?, tracking_unit=?,
                       recovery_group=?, recovery_hours=?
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
            # Compact the ordering so new tasks continue to append cleanly.
            ordered = connection.execute("SELECT id FROM task_templates ORDER BY priority, id").fetchall()
            connection.executemany(
                "UPDATE task_templates SET priority=? WHERE id=?",
                [(index * 100, row["id"]) for index, row in enumerate(ordered, start=1)],
            )

    def move_task_priority(self, task_id: int, direction: int) -> bool:
        """Move a task up (-1) or down (+1) in the importance order."""
        if direction not in (-1, 1):
            raise ValueError("Direction must be -1 (up) or 1 (down).")
        with self._connect() as connection:
            ordered = connection.execute(
                "SELECT id, priority FROM task_templates ORDER BY priority, id"
            ).fetchall()
            ids = [int(row["id"]) for row in ordered]
            try:
                index = ids.index(int(task_id))
            except ValueError:
                raise KeyError(f"Task {task_id} does not exist.") from None
            other_index = index + direction
            if not 0 <= other_index < len(ordered):
                return False
            first = ordered[index]
            second = ordered[other_index]
            connection.execute(
                "UPDATE task_templates SET priority=? WHERE id=?",
                (int(second["priority"]), int(first["id"])),
            )
            connection.execute(
                "UPDATE task_templates SET priority=? WHERE id=?",
                (int(first["priority"]), int(second["id"])),
            )
            return True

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
                    duration_minutes, tracking_unit, recovery_group, recovery_hours,
                    status, snoozed_count, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)""",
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
                        item.task.recovery_group,
                        item.task.recovery_hours,
                        now_text,
                    )
                    for item in scheduled_tasks
                ],
            )

    def reschedule_day_plan(
        self,
        plan_date: date,
        day_start: int,
        day_end: int,
        task_count: int,
        min_gap_minutes: int,
        busy_periods: Sequence[BusyPeriod],
        scheduled_tasks: Sequence[ScheduledTask],
    ) -> list[int]:
        """Replace only unfinished reminders, preserving completed work and its results.

        Existing pending/notified reminders are marked as rescheduled instead of
        deleted. This keeps auditability and, importantly, never cascades into
        activity_sessions linked to completed reminders.
        """
        date_text = self._date_text(plan_date)
        now_text = datetime.now().isoformat(timespec="seconds")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO daily_plans
                   (plan_date, day_start, day_end, task_count, min_gap_minutes, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(plan_date) DO UPDATE SET
                     day_start=excluded.day_start, day_end=excluded.day_end,
                     task_count=excluded.task_count, min_gap_minutes=excluded.min_gap_minutes,
                     created_at=excluded.created_at""",
                (date_text, day_start, day_end, task_count, min_gap_minutes, now_text),
            )
            old_rows = connection.execute(
                "SELECT id FROM reminders WHERE plan_date=? AND status IN ('pending', 'notified')",
                (date_text,),
            ).fetchall()
            replaced_ids = [int(row["id"]) for row in old_rows]
            if replaced_ids:
                connection.executemany(
                    "UPDATE reminders SET status='rescheduled' WHERE id=?",
                    [(reminder_id,) for reminder_id in replaced_ids],
                )
            connection.execute("DELETE FROM busy_periods WHERE plan_date=?", (date_text,))
            connection.executemany(
                """INSERT INTO busy_periods (plan_date, start_minute, end_minute, label)
                   VALUES (?, ?, ?, ?)""",
                [(date_text, item.start_minute, item.end_minute, item.label) for item in busy_periods],
            )
            connection.executemany(
                """INSERT INTO reminders
                   (plan_date, scheduled_at, template_id, name, description, category,
                    duration_minutes, tracking_unit, recovery_group, recovery_hours,
                    status, snoozed_count, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)""",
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
                        item.task.recovery_group,
                        item.task.recovery_hours,
                        now_text,
                    )
                    for item in scheduled_tasks
                ],
            )
        return replaced_ids

    def get_reminders(self, plan_date: date) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT * FROM reminders WHERE plan_date = ?
                   ORDER BY scheduled_at, id""",
                (self._date_text(plan_date),),
            ).fetchall()
        return [dict(row) for row in rows]


    @staticmethod
    def _reminder_task_fields(
        connection: sqlite3.Connection,
        task_template_id: int | None,
        name: str,
        description: str,
        category: str,
        duration_minutes: int,
        tracking_unit: str,
        recovery_group: str,
        recovery_hours: float,
        save_as_task: bool = False,
    ) -> tuple:
        """Resolve an existing template or validate a custom reminder."""
        if task_template_id is not None:
            row = connection.execute(
                """SELECT id, name, description, category, duration_minutes,
                          tracking_unit, recovery_group, recovery_hours
                   FROM task_templates
                   WHERE id=? AND enabled=1""",
                (int(task_template_id),),
            ).fetchone()
            if row is None:
                raise ValueError("The selected task is no longer available.")

            return (
                int(row["id"]), row["name"], row["description"],
                row["category"], int(row["duration_minutes"]),
                row["tracking_unit"], row["recovery_group"],
                float(row["recovery_hours"]),
            )

        fields = Database._validate_task_fields(
            name, description, category, duration_minutes, 1.0,
            tracking_unit, recovery_group, recovery_hours,
        )

        (
            clean_name, clean_description, clean_category, duration,
            _weight, clean_tracking, clean_group, recovery,
        ) = fields

        template_id = None

        if save_as_task:
            cursor = connection.execute(
                """INSERT INTO task_templates
                   (name, description, category, duration_minutes, weight,
                    tracking_unit, recovery_group, recovery_hours, priority, enabled)
                   VALUES (?, ?, ?, ?, 1.0, ?, ?, ?,
                           (SELECT COALESCE(MAX(priority), 0) + 100
                            FROM task_templates), 1)""",
                (
                    clean_name, clean_description, clean_category,
                    duration, clean_tracking, clean_group, recovery,
                ),
            )
            template_id = int(cursor.lastrowid)

        return (
            template_id, clean_name, clean_description, clean_category,
            duration, clean_tracking, clean_group, recovery,
        )

    @staticmethod
    def _reminder_slot_is_valid(
        connection: sqlite3.Connection,
        plan_date: date,
        plan: sqlite3.Row,
        fields: tuple,
        scheduled_at: datetime,
        now: datetime,
        exclude_reminder_id: int | None = None,
    ) -> bool:
        """Check a proposed time against all daily and recovery constraints."""
        if scheduled_at.date() != plan_date or scheduled_at <= now:
            return False

        (
            _template_id, name, _description, _category,
            duration, _tracking, recovery_group, recovery_hours,
        ) = fields

        start = scheduled_at.hour * 60 + scheduled_at.minute
        end = start + duration

        if start < int(plan["day_start"]) or end > int(plan["day_end"]):
            return False

        busy_rows = connection.execute(
            """SELECT start_minute, end_minute FROM busy_periods
               WHERE plan_date=?""",
            (plan_date.isoformat(),),
        ).fetchall()

        if any(
            start < int(row["end_minute"])
            and end > int(row["start_minute"])
            for row in busy_rows
        ):
            return False

        existing_rows = connection.execute(
            """SELECT id, scheduled_at, duration_minutes,
                      recovery_group, recovery_hours
               FROM reminders
               WHERE plan_date=? AND status IN ('pending', 'notified')""",
            (plan_date.isoformat(),),
        ).fetchall()

        minimum_gap = int(plan["min_gap_minutes"])

        for row in existing_rows:
            if exclude_reminder_id is not None and int(row["id"]) == exclude_reminder_id:
                continue

            other_at = datetime.fromisoformat(row["scheduled_at"])
            other_start = other_at.hour * 60 + other_at.minute
            other_end = other_start + max(1, int(row["duration_minutes"]))

            if abs(start - other_start) < minimum_gap:
                return False

            if start < other_end and end > other_start:
                return False

            other_group = str(row["recovery_group"] or "").strip().casefold()
            if (
                recovery_group
                and recovery_group.strip().casefold() == other_group
            ):
                required_hours = max(
                    float(recovery_hours or 0),
                    float(row["recovery_hours"] or 0),
                )
                if abs((scheduled_at - other_at).total_seconds()) < required_hours * 3600:
                    return False

        if recovery_group and recovery_hours > 0:
            since = (now - timedelta(hours=168)).isoformat(timespec="seconds")
            completed_rows = connection.execute(
                """SELECT recovery_group, recovery_hours, completed_at
                   FROM reminders
                   WHERE status='completed'
                     AND completed_at>=? AND recovery_group<>''
                   UNION ALL
                   SELECT recovery_group, recovery_hours, completed_at
                   FROM activity_sessions
                   WHERE reminder_id IS NULL
                     AND completed_at>=? AND recovery_group<>''""",
                (since, since),
            ).fetchall()

            group = recovery_group.strip().casefold()

            for session in completed_rows:
                if str(session["recovery_group"]).strip().casefold() != group:
                    continue

                completed_at = datetime.fromisoformat(session["completed_at"])
                if completed_at > scheduled_at:
                    continue

                required_hours = max(
                    float(recovery_hours),
                    float(session["recovery_hours"] or 0),
                )

                if scheduled_at - completed_at < timedelta(hours=required_hours):
                    return False

        return True

    @staticmethod
    def _valid_reminder_times(
        connection: sqlite3.Connection,
        plan_date: date,
        plan: sqlite3.Row,
        fields: tuple,
        now: datetime,
        exclude_reminder_id: int | None = None,
    ) -> list[datetime]:
        """Return valid future times in five-minute increments."""
        duration = int(fields[4])
        first_minute = max(
            int(plan["day_start"]),
            now.hour * 60 + now.minute + (1 if now.second or now.microsecond else 0)
            if now.date() == plan_date else int(plan["day_start"]),
        )
        first_minute = ((first_minute + 4) // 5) * 5

        latest_minute = int(plan["day_end"]) - duration
        candidates = []

        for minute in range(first_minute, latest_minute + 1, 5):
            candidate = datetime.combine(
                plan_date, datetime.min.time()
            ).replace(hour=minute // 60, minute=minute % 60)

            if Database._reminder_slot_is_valid(
                connection, plan_date, plan, fields, candidate,
                now, exclude_reminder_id,
            ):
                candidates.append(candidate)

        return candidates


    def add_daily_reminder(
        self,
        plan_date: date,
        *,
        task_template_id: int | None = None,
        name: str = "",
        description: str = "",
        category: str = "",
        duration_minutes: int = 5,
        tracking_unit: str = "",
        recovery_group: str = "",
        recovery_hours: float = 0.0,
        save_as_task: bool = False,
        scheduled_at: datetime | None = None,
        now: datetime | None = None,
    ) -> int:
        """Add a one-off reminder, optionally saving a custom task template."""
        now = now or datetime.now()
        date_text = self._date_text(plan_date)

        if now.date() != plan_date:
            raise ValueError("You can only add reminders to today's schedule.")

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            plan = connection.execute(
                "SELECT * FROM daily_plans WHERE plan_date=?",
                (date_text,),
            ).fetchone()

            if plan is None:
                raise ValueError("Create today's schedule before adding reminders.")

            fields = self._reminder_task_fields(
                connection, task_template_id, name, description, category,
                duration_minutes, tracking_unit, recovery_group,
                recovery_hours, save_as_task,
            )

            if scheduled_at is None:
                candidates = self._valid_reminder_times(
                    connection, plan_date, plan, fields, now,
                )
                if not candidates:
                    raise ValueError("There is no suitable time available today.")
                scheduled_at = random.choice(candidates)
            elif not self._reminder_slot_is_valid(
                connection, plan_date, plan, fields, scheduled_at, now,
            ):
                raise ValueError(
                    "That time is unavailable. Check your schedule, busy periods "
                    "and recovery requirements."
                )

            template_id, task_name, task_description, task_category, duration, tracking, group, recovery = fields

            cursor = connection.execute(
                """INSERT INTO reminders
                   (plan_date, scheduled_at, template_id, name, description,
                    category, duration_minutes, tracking_unit, recovery_group,
                    recovery_hours, status, snoozed_count, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)""",
                (
                    date_text,
                    scheduled_at.isoformat(timespec="seconds"),
                    template_id,
                    task_name,
                    task_description,
                    task_category,
                    duration,
                    tracking,
                    group,
                    recovery,
                    now.isoformat(timespec="seconds"),
                ),
            )

            return int(cursor.lastrowid)

    def edit_daily_reminder(
        self,
        reminder_id: int,
        *,
        task_template_id: int | None = None,
        name: str = "",
        description: str = "",
        category: str = "",
        duration_minutes: int = 5,
        tracking_unit: str = "",
        recovery_group: str = "",
        recovery_hours: float = 0.0,
        scheduled_at: datetime | None = None,
        now: datetime | None = None,
    ) -> None:
        """Edit an unfinished reminder without changing its identity or history."""
        now = now or datetime.now()

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            reminder = connection.execute(
                "SELECT * FROM reminders WHERE id=?",
                (int(reminder_id),),
            ).fetchone()

            if reminder is None:
                raise KeyError(f"Reminder {reminder_id} does not exist.")

            if reminder["status"] not in ("pending", "notified", "skipped"):
                raise ValueError("Only unfinished or skipped reminders can be edited.")

            plan_date = date.fromisoformat(reminder["plan_date"])

            if plan_date != now.date():
                raise ValueError("Only today's reminders can be edited.")

            plan = connection.execute(
                "SELECT * FROM daily_plans WHERE plan_date=?",
                (reminder["plan_date"],),
            ).fetchone()

            if plan is None:
                raise ValueError("There is no schedule for this reminder.")

            fields = self._reminder_task_fields(
                connection, task_template_id, name, description, category,
                duration_minutes, tracking_unit, recovery_group,
                recovery_hours,
            )

            if scheduled_at is None:
                scheduled_at = datetime.fromisoformat(reminder["scheduled_at"])

            if reminder["status"] != "skipped" and not self._reminder_slot_is_valid(
                connection, plan_date, plan, fields, scheduled_at, now,
                exclude_reminder_id=int(reminder_id),
            ):
                raise ValueError(
                    "That time is unavailable. Check your schedule, busy periods "
                    "and recovery requirements."
                )

            template_id, task_name, task_description, task_category, duration, tracking, group, recovery = fields

            connection.execute(
                """UPDATE reminders
                   SET scheduled_at=?, template_id=?, name=?, description=?,
                       category=?, duration_minutes=?, tracking_unit=?,
                       recovery_group=?, recovery_hours=?
                   WHERE id=?""",
                (
                    scheduled_at.isoformat(timespec="seconds"),
                    template_id,
                    task_name,
                    task_description,
                    task_category,
                    duration,
                    tracking,
                    group,
                    recovery,
                    int(reminder_id),
                ),
            )

    def restore_skipped_reminder(
        self,
        reminder_id: int,
        now: datetime | None = None,
    ) -> datetime:
        """Restore a skipped reminder at a randomly selected valid future time."""
        now = now or datetime.now()

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            reminder = connection.execute(
                "SELECT * FROM reminders WHERE id=? AND status='skipped'",
                (int(reminder_id),),
            ).fetchone()

            if reminder is None:
                raise ValueError("That reminder is not skipped or no longer exists.")

            plan_date = date.fromisoformat(reminder["plan_date"])

            if plan_date != now.date():
                raise ValueError("Only today's skipped reminders can be restored.")

            plan = connection.execute(
                "SELECT * FROM daily_plans WHERE plan_date=?",
                (reminder["plan_date"],),
            ).fetchone()

            if plan is None:
                raise ValueError("There is no schedule for this reminder.")

            fields = (
                reminder["template_id"],
                reminder["name"],
                reminder["description"],
                reminder["category"],
                int(reminder["duration_minutes"]),
                reminder["tracking_unit"],
                reminder["recovery_group"],
                float(reminder["recovery_hours"]),
            )

            candidates = self._valid_reminder_times(
                connection, plan_date, plan, fields, now,
                exclude_reminder_id=int(reminder_id),
            )

            if not candidates:
                raise ValueError("There is no suitable time available to restore this reminder.")

            scheduled_at = random.choice(candidates)

            connection.execute(
                """UPDATE reminders
                   SET status='pending', scheduled_at=?
                   WHERE id=? AND status='skipped'""",
                (
                    scheduled_at.isoformat(timespec="seconds"),
                    int(reminder_id),
                ),
            )

            return scheduled_at


    def move_daily_reminder(
        self,
        reminder_id: int,
        direction: int,
        now: datetime | None = None,
    ) -> bool:
        """Swap an upcoming reminder with its adjacent upcoming reminder.

        direction is -1 for earlier and +1 for later. Only future pending
        reminders can be moved. The complete remaining schedule is validated
        before either time is changed.
        """
        if direction not in (-1, 1):
            raise ValueError("Direction must be -1 (earlier) or 1 (later).")

        now = now or datetime.now()
        date_text = self._date_text(now.date())

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            plan = connection.execute(
                "SELECT * FROM daily_plans WHERE plan_date=?",
                (date_text,),
            ).fetchone()

            if plan is None:
                raise ValueError("There is no schedule for today.")

            reminders = connection.execute(
                """SELECT * FROM reminders
                   WHERE plan_date=? AND status='pending'
                   ORDER BY scheduled_at, id""",
                (date_text,),
            ).fetchall()

            # Only future reminders can be manually reordered.
            upcoming = [
                dict(row) for row in reminders
                if datetime.fromisoformat(row["scheduled_at"]) > now
            ]

            selected_index = next(
                (i for i, item in enumerate(upcoming)
                 if int(item["id"]) == int(reminder_id)),
                None,
            )

            if selected_index is None:
                raise ValueError(
                    "Select an upcoming scheduled reminder. "
                    "Reminders that are due or already completed cannot be moved."
                )

            other_index = selected_index + direction
            if not 0 <= other_index < len(upcoming):
                return False

            first = upcoming[selected_index]
            second = upcoming[other_index]

            first_time = first["scheduled_at"]
            second_time = second["scheduled_at"]

            # Swap the two actual notification times.
            first["scheduled_at"], second["scheduled_at"] = second_time, first_time

            busy_rows = connection.execute(
                """SELECT start_minute, end_minute
                   FROM busy_periods WHERE plan_date=?""",
                (date_text,),
            ).fetchall()
            busy_periods = [
                (int(row["start_minute"]), int(row["end_minute"]))
                for row in busy_rows
            ]

            def minute_of_day(value: datetime) -> int:
                return value.hour * 60 + value.minute

            # Every remaining reminder must still fit inside the available day
            # and must not overlap a busy period.
            for item in upcoming:
                scheduled = datetime.fromisoformat(item["scheduled_at"])
                start = minute_of_day(scheduled)
                end = start + max(1, int(item["duration_minutes"]))

                if start < int(plan["day_start"]) or end > int(plan["day_end"]):
                    raise ValueError(
                        f"{item['name']} would fall outside your available day."
                    )

                if any(start < busy_end and end > busy_start
                       for busy_start, busy_end in busy_periods):
                    raise ValueError(
                        f"{item['name']} would overlap one of your busy periods."
                    )

            # Preserve the configured minimum gap between reminder start times.
            ordered = sorted(
                upcoming,
                key=lambda item: (
                    datetime.fromisoformat(item["scheduled_at"]),
                    int(item["id"]),
                ),
            )
            minimum_gap = int(plan["min_gap_minutes"])
            for previous, following in zip(ordered, ordered[1:]):
                difference = (
                    datetime.fromisoformat(following["scheduled_at"])
                    - datetime.fromisoformat(previous["scheduled_at"])
                ).total_seconds() / 60

                if difference < minimum_gap:
                    raise ValueError(
                        f"This move would break your {minimum_gap}-minute minimum gap."
                    )

            # Preserve recovery spacing between tasks using the same recovery group.
            for index, first_item in enumerate(ordered):
                first_group = str(first_item["recovery_group"] or "").strip().casefold()
                if not first_group:
                    continue

                first_at = datetime.fromisoformat(first_item["scheduled_at"])
                for second_item in ordered[index + 1:]:
                    second_group = str(second_item["recovery_group"] or "").strip().casefold()
                    if first_group != second_group:
                        continue

                    second_at = datetime.fromisoformat(second_item["scheduled_at"])
                    required_hours = max(
                        float(first_item["recovery_hours"] or 0),
                        float(second_item["recovery_hours"] or 0),
                    )
                    if (second_at - first_at).total_seconds() < required_hours * 3600:
                        raise ValueError(
                            "This move would break the recovery period between "
                            f"{first_item['name']} and {second_item['name']}."
                        )

            # Also respect recovery periods from work completed in the last seven days.
            since = (now - timedelta(hours=168)).isoformat(timespec="seconds")
            completed_rows = connection.execute(
                """SELECT recovery_group, recovery_hours, completed_at
                   FROM reminders
                   WHERE status='completed'
                     AND completed_at>=? AND recovery_group<>''

                   UNION ALL

                   SELECT recovery_group, recovery_hours, completed_at
                   FROM activity_sessions
                   WHERE reminder_id IS NULL
                     AND completed_at>=? AND recovery_group<>''""",
                (since, since),
            ).fetchall()

            for item in upcoming:
                group = str(item["recovery_group"] or "").strip().casefold()
                if not group:
                    continue

                scheduled = datetime.fromisoformat(item["scheduled_at"])
                for session in completed_rows:
                    if str(session["recovery_group"]).strip().casefold() != group:
                        continue

                    completed_at = datetime.fromisoformat(session["completed_at"])
                    if completed_at > scheduled:
                        continue

                    recovery_hours = max(
                        float(item["recovery_hours"] or 0),
                        float(session["recovery_hours"] or 0),
                    )
                    if scheduled - completed_at < timedelta(hours=recovery_hours):
                        raise ValueError(
                            f"{item['name']} would be too soon after recently "
                            "completed work in the same recovery group."
                        )

            connection.execute(
                "UPDATE reminders SET scheduled_at=? WHERE id=?",
                (second_time, int(first["id"])),
            )
            connection.execute(
                "UPDATE reminders SET scheduled_at=? WHERE id=?",
                (first_time, int(second["id"])),
            )

        return True

    def get_completed_task_template_ids(self, plan_date: date) -> set[int]:
        """Return task templates completed through reminders or manual logs on a day."""
        start_text = datetime.combine(plan_date, datetime.min.time()).isoformat(timespec="seconds")
        end_text = datetime.combine(plan_date + timedelta(days=1), datetime.min.time()).isoformat(timespec="seconds")
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT template_id AS task_id FROM reminders
                   WHERE plan_date=? AND status='completed' AND template_id IS NOT NULL
                   UNION
                   SELECT task_template_id AS task_id FROM activity_sessions
                   WHERE completed_at>=? AND completed_at<? AND task_template_id IS NOT NULL""",
                (self._date_text(plan_date), start_text, end_text),
            ).fetchall()
        return {int(row["task_id"]) for row in rows}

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
                reminder = connection.execute(
                    "SELECT * FROM reminders WHERE id=? AND status IN ('pending', 'notified')",
                    (int(reminder_id),),
                ).fetchone()
                if reminder is None:
                    return
                connection.execute(
                    """UPDATE reminders SET status='completed', completed_at=?, result_value=?
                       WHERE id=? AND status IN ('pending', 'notified')""",
                    (now_text, result_value, reminder_id),
                )
                if result_value is not None and reminder["tracking_unit"]:
                    connection.execute(
                        """INSERT INTO activity_sessions
                           (reminder_id, task_template_id, task_name, category, tracking_unit,
                            recovery_group, recovery_hours, result_value, completed_at, notes, source)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'reminder')
                           ON CONFLICT(reminder_id) DO UPDATE SET
                             task_template_id=excluded.task_template_id,
                             task_name=excluded.task_name, category=excluded.category,
                             tracking_unit=excluded.tracking_unit,
                             recovery_group=excluded.recovery_group, recovery_hours=excluded.recovery_hours,
                             result_value=excluded.result_value, completed_at=excluded.completed_at""",
                        (reminder_id, reminder["template_id"], reminder["name"], reminder["category"],
                         reminder["tracking_unit"], reminder["recovery_group"], reminder["recovery_hours"],
                         result_value, now_text),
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
        """Return summaries grouped by task template, preserving history after task renames."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT s.task_template_id, COALESCE(t.name, s.task_name) AS name,
                          MAX(s.category) AS category, s.tracking_unit,
                          COUNT(*) AS sessions,
                          SUM(s.result_value) AS total_value,
                          AVG(s.result_value) AS average_value,
                          MAX(s.result_value) AS best_value,
                          MAX(s.completed_at) AS last_completed_at
                   FROM activity_sessions s
                   LEFT JOIN task_templates t ON t.id=s.task_template_id
                   GROUP BY s.task_template_id, s.tracking_unit,
                            CASE WHEN s.task_template_id IS NULL THEN s.task_name ELSE '' END,
                            t.name
                   ORDER BY name COLLATE NOCASE"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get_task_result_history(
        self, name: str, tracking_unit: str, task_template_id: int | None = None
    ) -> list[dict]:
        """Return recorded results for one task, newest first.

        When a template ID is supplied, use it as the stable identity so previous
        entries remain together after the user renames the task.
        """
        with self._connect() as connection:
            if task_template_id is not None:
                rows = connection.execute(
                    """SELECT id AS session_id, reminder_id, task_template_id, task_name AS name,
                              category, recovery_group, recovery_hours, plan_date, completed_at,
                              result_value, tracking_unit, notes, source
                       FROM activity_sessions
                       LEFT JOIN (SELECT id AS reminder_key, plan_date FROM reminders) AS reminder_dates
                         ON activity_sessions.reminder_id = reminder_dates.reminder_key
                       WHERE task_template_id=? AND tracking_unit=?
                       ORDER BY completed_at DESC, id DESC LIMIT 200""",
                    (int(task_template_id), tracking_unit),
                ).fetchall()
            else:
                rows = connection.execute(
                    """SELECT id AS session_id, reminder_id, task_template_id, task_name AS name,
                              category, recovery_group, recovery_hours, plan_date, completed_at,
                              result_value, tracking_unit, notes, source
                       FROM activity_sessions
                       LEFT JOIN (SELECT id AS reminder_key, plan_date FROM reminders) AS reminder_dates
                         ON activity_sessions.reminder_id = reminder_dates.reminder_key
                       WHERE task_name=? AND tracking_unit=?
                       ORDER BY completed_at DESC, id DESC LIMIT 200""",
                    (name, tracking_unit),
                ).fetchall()
        return [dict(row) for row in rows]

    def update_session(
        self, session_id: int, result_value: float, notes: str = "",
        completed_at: datetime | None = None
    ) -> None:
        """Correct a previously logged result, date/time and notes."""
        try:
            value = float(result_value)
        except (TypeError, ValueError):
            raise ValueError("A recorded result must be a non-negative number.") from None
        if not math.isfinite(value) or value < 0:
            raise ValueError("A recorded result must be a non-negative number.")
        notes = (notes or "").strip()
        if len(notes) > 1000:
            raise ValueError("Session notes must be 1000 characters or fewer.")
        completed_at = completed_at or datetime.now()
        completed_text = completed_at.isoformat(timespec="seconds")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT reminder_id FROM activity_sessions WHERE id=?", (int(session_id),)
            ).fetchone()
            if row is None:
                raise KeyError(f"Session {session_id} does not exist.")
            connection.execute(
                "UPDATE activity_sessions SET result_value=?, notes=?, completed_at=? WHERE id=?",
                (value, notes, completed_text, int(session_id)),
            )
            if row["reminder_id"] is not None:
                connection.execute(
                    "UPDATE reminders SET result_value=?, completed_at=? WHERE id=?",
                    (value, completed_text, row["reminder_id"]),
                )

    def delete_session(self, session_id: int) -> None:
        """Remove a result from progress without deleting its completed reminder."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT reminder_id FROM activity_sessions WHERE id=?", (int(session_id),)
            ).fetchone()
            if row is None:
                raise KeyError(f"Session {session_id} does not exist.")
            if row["reminder_id"] is not None:
                connection.execute(
                    "UPDATE reminders SET result_value=NULL WHERE id=?", (row["reminder_id"],)
                )
            connection.execute("DELETE FROM activity_sessions WHERE id=?", (int(session_id),))

    def add_manual_session(
        self, task_template_id: int, result_value: float, completed_at: datetime | None = None,
        notes: str = ""
    ) -> int:
        """Log a completed tracked activity that was not created by a reminder."""
        try:
            value = float(result_value)
        except (TypeError, ValueError):
            raise ValueError("A recorded result must be a non-negative number.") from None
        if not math.isfinite(value) or value < 0:
            raise ValueError("A recorded result must be a non-negative number.")
        notes = (notes or "").strip()
        if len(notes) > 1000:
            raise ValueError("Session notes must be 1000 characters or fewer.")
        completed_at = completed_at or datetime.now()
        with self._connect() as connection:
            task = connection.execute(
                """SELECT id, name, category, tracking_unit, recovery_group, recovery_hours
                   FROM task_templates WHERE id=?""", (int(task_template_id),)
            ).fetchone()
            if task is None:
                raise KeyError(f"Task {task_template_id} does not exist.")
            if not task["tracking_unit"]:
                raise ValueError("This task does not have a result metric configured.")
            cursor = connection.execute(
                """INSERT INTO activity_sessions
                   (reminder_id, task_template_id, task_name, category, tracking_unit,
                    recovery_group, recovery_hours, result_value, completed_at, notes, source)
                   VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual')""",
                (task["id"], task["name"], task["category"], task["tracking_unit"],
                 task["recovery_group"], task["recovery_hours"], value,
                 completed_at.isoformat(timespec="seconds"), notes),
            )
            return int(cursor.lastrowid)

    def set_task_goal(self, task_template_id: int, goal_type: str, target_value: float) -> None:
        """Create or update one personal goal for a tracked task."""
        if goal_type not in {"best", "weekly_total", "weekly_sessions"}:
            raise ValueError("Choose a valid goal type.")
        try:
            target = float(target_value)
        except (TypeError, ValueError):
            raise ValueError("Goal target must be a positive number.") from None
        if not math.isfinite(target) or target <= 0:
            raise ValueError("Goal target must be a positive number.")
        if goal_type == "weekly_sessions" and not target.is_integer():
            raise ValueError("Weekly session goals must be a whole number.")
        with self._connect() as connection:
            task = connection.execute(
                "SELECT tracking_unit FROM task_templates WHERE id=?", (int(task_template_id),)
            ).fetchone()
            if task is None:
                raise KeyError(f"Task {task_template_id} does not exist.")
            if not task["tracking_unit"]:
                raise ValueError("Configure a result metric for this task before setting a goal.")
            connection.execute(
                """INSERT INTO task_goals (task_template_id, goal_type, target_value, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(task_template_id) DO UPDATE SET
                     goal_type=excluded.goal_type, target_value=excluded.target_value,
                     updated_at=excluded.updated_at""",
                (int(task_template_id), goal_type, target, datetime.now().isoformat(timespec="seconds")),
            )

    def delete_task_goal(self, task_template_id: int) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM task_goals WHERE task_template_id=?", (int(task_template_id),))

    def get_task_goals(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT g.task_template_id, g.goal_type, g.target_value, t.name, t.tracking_unit
                   FROM task_goals g JOIN task_templates t ON t.id=g.task_template_id
                   ORDER BY t.name COLLATE NOCASE"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get_task_goal_progress(self, task_template_id: int, goal_type: str, now: datetime | None = None) -> float:
        now = now or datetime.now()
        with self._connect() as connection:
            if goal_type == "best":
                row = connection.execute(
                    """SELECT COALESCE(MAX(result_value), 0) FROM activity_sessions
                       WHERE task_template_id=? AND completed_at<=?""",
                    (int(task_template_id), now.isoformat(timespec="seconds")),
                ).fetchone()
            elif goal_type == "weekly_total":
                week_start = (now.date() - timedelta(days=now.weekday()))
                start_text = datetime.combine(week_start, datetime.min.time()).isoformat(timespec="seconds")
                row = connection.execute(
                    """SELECT COALESCE(SUM(result_value), 0) FROM activity_sessions
                       WHERE task_template_id=? AND completed_at>=? AND completed_at<=?""",
                    (int(task_template_id), start_text, now.isoformat(timespec="seconds")),
                ).fetchone()
            elif goal_type == "weekly_sessions":
                week_start = now.date() - timedelta(days=now.weekday())
                start_text = datetime.combine(week_start, datetime.min.time()).isoformat(timespec="seconds")
                row = connection.execute(
                    """SELECT COUNT(*) FROM activity_sessions
                       WHERE task_template_id=? AND completed_at>=? AND completed_at<=?""",
                    (int(task_template_id), start_text, now.isoformat(timespec="seconds")),
                ).fetchone()
            else:
                raise ValueError("Unknown goal type.")
        return float(row[0] if row else 0)

    def get_recent_completed_activities(self, since: datetime) -> list[dict]:
        """Return recent completed work, including completions with no logged result."""
        since_text = since.isoformat(timespec="seconds")
        with self._connect() as connection:
            reminders = connection.execute(
                """SELECT recovery_group, recovery_hours, completed_at
                   FROM reminders
                   WHERE status='completed' AND completed_at>=? AND recovery_group<>''""",
                (since_text,),
            ).fetchall()
            manual = connection.execute(
                """SELECT recovery_group, recovery_hours, completed_at
                   FROM activity_sessions
                   WHERE reminder_id IS NULL AND completed_at>=? AND recovery_group<>''""",
                (since_text,),
            ).fetchall()
        return [dict(row) for row in [*reminders, *manual]]

    def get_daily_counts(self, plan_date: date) -> dict[str, int]:
        counts = {"total": 0, "completed": 0, "skipped": 0, "missed": 0, "pending": 0, "notified": 0}
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT status, COUNT(*) AS amount FROM reminders
                   WHERE plan_date = ? AND status <> 'rescheduled' GROUP BY status""",
                (self._date_text(plan_date),),
            ).fetchall()
        for row in rows:
            counts[row["status"]] = row["amount"]
            counts["total"] += row["amount"]
        return counts
