from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from typing import Iterator
from datetime import date, datetime
from pathlib import Path

from database import Database
from scheduler import BusyPeriod, ScheduledTask
from tasks import Task


@contextmanager
def closed_sqlite_connection(path: Path) -> Iterator[sqlite3.Connection]:
    """Commit a test-fixture transaction and always close its SQLite handle.

    sqlite3.Connection as a context manager commits or rolls back, but does not
    close the connection. Explicit closure is required on Windows before the
    temporary directory can remove the database file.
    """
    connection = sqlite3.connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temp_dir.name) / "test.db")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_database_connection_is_closed_after_use(self) -> None:
        with self.database._connect() as connection:
            connection.execute("SELECT 1")

        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")

    def test_task_templates_can_be_added_updated_disabled_and_deleted(self) -> None:
        original_count = len(self.database.get_all_tasks())
        task_id = self.database.add_task(
            "Stretch break", "Stretch gently for a few minutes.", "Movement", 4, 1.5
        )
        self.assertEqual(len(self.database.get_all_tasks()), original_count + 1)

        created = next(task for task in self.database.get_all_tasks() if task["id"] == task_id)
        self.assertEqual(created["name"], "Stretch break")
        self.assertEqual(created["enabled"], 1)
        self.assertAlmostEqual(created["weight"], 1.5)

        self.database.update_task(
            task_id, "Shoulder mobility", "Move your shoulders gently.", "Mobility", 6, 2.0
        )
        updated = next(task for task in self.database.get_all_tasks() if task["id"] == task_id)
        self.assertEqual(updated["name"], "Shoulder mobility")
        self.assertEqual(updated["category"], "Mobility")
        self.assertEqual(updated["duration_minutes"], 6)
        self.assertAlmostEqual(updated["weight"], 2.0)

        self.database.set_task_enabled(task_id, False)
        disabled = next(task for task in self.database.get_all_tasks() if task["id"] == task_id)
        self.assertEqual(disabled["enabled"], 0)
        self.assertNotIn(task_id, [task.id for task in self.database.get_enabled_tasks()])

        self.database.set_task_enabled(task_id, True)
        self.assertIn(task_id, [task.id for task in self.database.get_enabled_tasks()])
        self.database.delete_task(task_id)
        self.assertNotIn(task_id, [task["id"] for task in self.database.get_all_tasks()])

    def test_cannot_disable_or_delete_the_last_enabled_task(self) -> None:
        tasks = self.database.get_enabled_tasks()
        for task in tasks[1:]:
            self.database.set_task_enabled(int(task.id), False)
        remaining_id = int(tasks[0].id)

        with self.assertRaisesRegex(ValueError, "At least one task"):
            self.database.set_task_enabled(remaining_id, False)
        with self.assertRaisesRegex(ValueError, "At least one task"):
            self.database.delete_task(remaining_id)
        self.assertEqual(len(self.database.get_enabled_tasks()), 1)

    def test_task_validation_rejects_invalid_values(self) -> None:
        with self.assertRaisesRegex(ValueError, "task name"):
            self.database.add_task("  ", "Description", "Exercise", 5, 1.0)
        with self.assertRaisesRegex(ValueError, "between 1 and 180"):
            self.database.add_task("Too long", "Description", "Exercise", 181, 1.0)
        with self.assertRaisesRegex(ValueError, "between 0.1 and 5.0"):
            self.database.add_task("Odd weight", "Description", "Exercise", 5, 5.1)

    def test_save_plan_and_claim_due_reminder(self) -> None:
        today = date(2026, 12, 10)
        task = self.database.get_enabled_tasks()[0]
        scheduled = ScheduledTask(datetime(2026, 12, 10, 11, 50), task)
        self.database.save_day_plan(
            today,
            8 * 60,
            22 * 60,
            1,
            60,
            [BusyPeriod(9 * 60, 10 * 60, "Lecture")],
            [scheduled],
        )

        self.assertIsNotNone(self.database.get_plan(today))
        self.assertEqual(len(self.database.get_busy_periods(today)), 1)

        due = self.database.claim_due_reminders(datetime(2026, 12, 10, 12, 0), grace_minutes=25)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]["status"], "pending")  # The returned row is the pre-update snapshot.
        self.assertEqual(self.database.get_reminders(today)[0]["status"], "notified")

    def test_daily_reminders_can_swap_times(self) -> None:
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        first_id = self.database.add_task(
            "Task A", "First test task.", "Test", 5, 1.0
        )
        second_id = self.database.add_task(
            "Task B", "Second test task.", "Test", 5, 1.0
        )

        tasks = {
            task.id: task for task in self.database.get_enabled_tasks()
        }

        self.database.save_day_plan(
            day,
            8 * 60,
            22 * 60,
            2,
            60,
            [],
            [
                ScheduledTask(datetime(2026, 12, 10, 12, 0), tasks[first_id]),
                ScheduledTask(datetime(2026, 12, 10, 14, 0), tasks[second_id]),
            ],
        )

        reminders = self.database.get_reminders(day)
        first_reminder = next(r for r in reminders if r["template_id"] == first_id)
        second_reminder = next(r for r in reminders if r["template_id"] == second_id)

        moved = self.database.move_daily_reminder(
            int(second_reminder["id"]),
            -1,
            now,
        )

        self.assertTrue(moved)

        updated = self.database.get_reminders(day)
        first_updated = next(r for r in updated if r["id"] == first_reminder["id"])
        second_updated = next(r for r in updated if r["id"] == second_reminder["id"])

        self.assertEqual(first_updated["scheduled_at"], "2026-12-10T14:00:00")
        self.assertEqual(second_updated["scheduled_at"], "2026-12-10T12:00:00")

    def test_daily_reminder_cannot_move_past_schedule_boundary(self) -> None:
        day = date(2026, 12, 10)
        task_id = self.database.add_task(
            "Task A", "A test task.", "Test", 5, 1.0
        )
        task = next(
            task for task in self.database.get_enabled_tasks()
            if task.id == task_id
        )

        self.database.save_day_plan(
            day,
            8 * 60,
            22 * 60,
            1,
            60,
            [],
            [ScheduledTask(datetime(2026, 12, 10, 12, 0), task)],
        )

        reminder = self.database.get_reminders(day)[0]

        moved = self.database.move_daily_reminder(
            int(reminder["id"]),
            -1,
            datetime(2026, 12, 10, 8, 0),
        )

        self.assertFalse(moved)

    def test_daily_reminder_swap_rejects_busy_period_overlap(self) -> None:
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        long_task_id = self.database.add_task(
            "Long task", "A longer test task.", "Test", 30, 1.0
        )
        short_task_id = self.database.add_task(
            "Short task", "A shorter test task.", "Test", 5, 1.0
        )

        tasks = {
            task.id: task for task in self.database.get_enabled_tasks()
        }

        self.database.save_day_plan(
            day,
            8 * 60,
            22 * 60,
            2,
            45,
            [BusyPeriod(13 * 60 + 15, 13 * 60 + 45, "Appointment")],
            [
                ScheduledTask(
                    datetime(2026, 12, 10, 12, 0),
                    tasks[long_task_id],
                ),
                ScheduledTask(
                    datetime(2026, 12, 10, 13, 0),
                    tasks[short_task_id],
                ),
            ],
        )

        reminders = self.database.get_reminders(day)
        long_reminder = next(
            r for r in reminders if r["template_id"] == long_task_id
        )

        with self.assertRaisesRegex(ValueError, "busy periods"):
            self.database.move_daily_reminder(
                int(long_reminder["id"]),
                1,
                now,
            )

        # The failed move must leave both original times unchanged.
        unchanged = self.database.get_reminders(day)
        self.assertEqual(
            [r["scheduled_at"] for r in unchanged],
            ["2026-12-10T12:00:00", "2026-12-10T13:00:00"],
        )



    def test_task_priority_order_can_be_rearranged_and_new_tasks_append(self) -> None:
        initial = self.database.get_all_tasks()
        self.assertGreaterEqual(len(initial), 2)
        first_id = int(initial[0]["id"])
        second_id = int(initial[1]["id"])

        self.assertTrue(self.database.move_task_priority(second_id, -1))
        reordered = self.database.get_all_tasks()
        self.assertEqual(int(reordered[0]["id"]), second_id)
        self.assertEqual(int(reordered[1]["id"]), first_id)

        self.assertFalse(self.database.move_task_priority(second_id, -1))
        self.assertTrue(self.database.move_task_priority(second_id, 1))
        self.assertEqual(int(self.database.get_all_tasks()[0]["id"]), first_id)

        new_id = self.database.add_task(
            "New custom task", "A custom activity.", "Other", 3, 1.0
        )
        self.assertEqual(int(self.database.get_all_tasks()[-1]["id"]), new_id)


    def test_completed_task_template_ids_include_manual_sessions(self) -> None:
        task = next(task for task in self.database.get_enabled_tasks() if task.name == "Pull-ups")
        day = date(2026, 12, 10)
        self.database.add_manual_session(
            int(task.id), 7, datetime(2026, 12, 10, 12, 0)
        )
        self.assertIn(int(task.id), self.database.get_completed_task_template_ids(day))
        self.assertEqual(self.database.get_completed_task_template_ids(date(2026, 12, 11)), set())

    def test_reschedule_replaces_only_unfinished_reminders_and_preserves_results(self) -> None:
        day = date(2026, 12, 10)
        tasks = self.database.get_enabled_tasks()
        pullups = next(task for task in tasks if task.name == "Pull-ups")
        walk = next(task for task in tasks if task.name == "Short walk")
        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 2, 60, [],
            [
                ScheduledTask(datetime(2026, 12, 10, 9, 0), pullups),
                ScheduledTask(datetime(2026, 12, 10, 11, 0), walk),
            ],
        )
        old = self.database.get_reminders(day)
        pullup_reminder = next(item for item in old if item["name"] == "Pull-ups")
        unfinished_reminder = next(item for item in old if item["name"] == "Short walk")
        self.database.update_reminder(
            int(pullup_reminder["id"]), "complete",
            now=datetime(2026, 12, 10, 9, 5), result_value=9,
        )

        replaced = self.database.reschedule_day_plan(
            day, 8 * 60, 21 * 60, 2, 45,
            [BusyPeriod(12 * 60, 14 * 60, "New appointment")],
            [ScheduledTask(datetime(2026, 12, 10, 15, 0), walk)],
        )

        self.assertEqual(replaced, [int(unfinished_reminder["id"])])
        reminders = self.database.get_reminders(day)
        completed = next(item for item in reminders if item["id"] == pullup_reminder["id"])
        replaced_old = next(item for item in reminders if item["id"] == unfinished_reminder["id"])
        new_pending = [item for item in reminders if item["status"] == "pending"]
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result_value"], 9)
        self.assertEqual(replaced_old["status"], "rescheduled")
        self.assertEqual(len(new_pending), 1)
        self.assertEqual(new_pending[0]["scheduled_at"], "2026-12-10T15:00:00")
        self.assertEqual(len(self.database.get_task_result_history("Pull-ups", "reps")), 1)
        self.assertEqual(self.database.get_daily_counts(day)["total"], 2)
        self.assertEqual(self.database.get_plan(day)["min_gap_minutes"], 45)
        self.assertEqual(self.database.get_busy_periods(day)[0].label, "New appointment")

    def test_tracked_task_results_are_saved_and_summarised(self) -> None:
        task = next(task for task in self.database.get_enabled_tasks() if task.name == "Pull-ups")
        for day, value in ((date(2026, 12, 10), 8), (date(2026, 12, 11), 11)):
            self.database.save_day_plan(
                day,
                8 * 60,
                22 * 60,
                1,
                60,
                [],
                [ScheduledTask(datetime.combine(day, datetime.min.time()).replace(hour=12), task)],
            )
            reminder = self.database.get_reminders(day)[0]
            self.assertEqual(reminder["tracking_unit"], "reps")
            self.database.update_reminder(
                int(reminder["id"]),
                "complete",
                now=datetime.combine(day, datetime.min.time()).replace(hour=12, minute=5),
                result_value=value,
            )

        summaries = self.database.get_tracked_task_summaries()
        pullups = next(item for item in summaries if item["name"] == "Pull-ups")
        self.assertEqual(pullups["sessions"], 2)
        self.assertEqual(pullups["total_value"], 19)
        self.assertEqual(pullups["average_value"], 9.5)
        self.assertEqual(pullups["best_value"], 11)
        history = self.database.get_task_result_history("Pull-ups", "reps")
        self.assertEqual([item["result_value"] for item in history], [11.0, 8.0])

    def test_tracking_units_can_be_configured_for_custom_tasks(self) -> None:
        task_id = self.database.add_task(
            "Dead hang", "Hang from a bar with control.", "Strength", 1, 1.0, "seconds"
        )
        task = next(item for item in self.database.get_all_tasks() if item["id"] == task_id)
        self.assertEqual(task["tracking_unit"], "seconds")
        self.database.update_task(
            task_id, "Dead hang", "Hang from a bar with control.", "Strength", 1, 1.0, "seconds"
        )
        task = next(item for item in self.database.get_all_tasks() if item["id"] == task_id)
        self.assertEqual(task["tracking_unit"], "seconds")

    def test_legacy_database_is_upgraded_and_existing_data_is_preserved(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        with closed_sqlite_connection(legacy_path) as connection:
            connection.executescript(
                """
                CREATE TABLE daily_plans (
                    plan_date TEXT PRIMARY KEY, day_start INTEGER NOT NULL,
                    day_end INTEGER NOT NULL, task_count INTEGER NOT NULL,
                    min_gap_minutes INTEGER NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE busy_periods (
                    id INTEGER PRIMARY KEY, plan_date TEXT NOT NULL,
                    start_minute INTEGER NOT NULL, end_minute INTEGER NOT NULL,
                    label TEXT NOT NULL DEFAULT 'Busy'
                );
                CREATE TABLE task_templates (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                    category TEXT NOT NULL, duration_minutes INTEGER NOT NULL,
                    weight REAL NOT NULL DEFAULT 1.0, enabled INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE reminders (
                    id INTEGER PRIMARY KEY, plan_date TEXT NOT NULL, scheduled_at TEXT NOT NULL,
                    template_id INTEGER, name TEXT NOT NULL, description TEXT NOT NULL,
                    category TEXT NOT NULL, duration_minutes INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending', snoozed_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL, completed_at TEXT, last_notified_at TEXT
                );
                INSERT INTO task_templates VALUES
                    (1, 'Pull-ups', 'A set of pull-ups', 'upper body', 2, 1.0, 1);
                INSERT INTO reminders VALUES
                    (1, '2026-12-10', '2026-12-10T12:00:00', 1, 'Pull-ups',
                     'A set of pull-ups', 'upper body', 2, 'pending', 0,
                     '2026-12-10T08:00:00', NULL, NULL);
                """
            )

        upgraded = Database(legacy_path)
        migrated_task = upgraded.get_enabled_tasks()[0]
        migrated_reminder = upgraded.get_reminder(1)
        self.assertEqual(migrated_task.tracking_unit, "reps")
        self.assertEqual(migrated_task.priority, 100)
        self.assertEqual(migrated_reminder["tracking_unit"], "reps")
        self.assertIsNone(migrated_reminder["result_value"])
        self.assertEqual(migrated_reminder["name"], "Pull-ups")

    def test_negative_or_non_finite_results_are_rejected(self) -> None:
        task = next(task for task in self.database.get_enabled_tasks() if task.name == "Pull-ups")
        day = date(2026, 12, 10)
        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 1, 60, [],
            [ScheduledTask(datetime(2026, 12, 10, 12), task)],
        )
        reminder_id = int(self.database.get_reminders(day)[0]["id"])
        with self.assertRaisesRegex(ValueError, "non-negative number"):
            self.database.update_reminder(reminder_id, "complete", result_value=-1)
        with self.assertRaisesRegex(ValueError, "non-negative number"):
            self.database.update_reminder(reminder_id, "complete", result_value=float("nan"))

    def test_snooze_moves_reminder_forward(self) -> None:
        today = date(2026, 12, 10)
        task = self.database.get_enabled_tasks()[0]
        self.database.save_day_plan(
            today,
            8 * 60,
            22 * 60,
            1,
            60,
            [],
            [ScheduledTask(datetime(2026, 12, 10, 11, 50), task)],
        )
        reminder_id = self.database.get_reminders(today)[0]["id"]
        self.database.claim_due_reminders(datetime(2026, 12, 10, 12, 0))
        self.database.update_reminder(reminder_id, "snooze", datetime(2026, 12, 10, 12, 0), 15)
        reminder = self.database.get_reminders(today)[0]
        self.assertEqual(reminder["status"], "pending")
        self.assertEqual(reminder["scheduled_at"], "2026-12-10T12:15:00")
        self.assertEqual(reminder["snoozed_count"], 1)

    def test_manual_sessions_can_be_added_edited_and_deleted(self) -> None:
        task = next(task for task in self.database.get_all_tasks() if task["name"] == "Pull-ups")
        completed_at = datetime(2026, 12, 10, 18, 30)
        session_id = self.database.add_manual_session(
            int(task["id"]), 9, completed_at, "After bouldering"
        )
        history = self.database.get_task_result_history("Pull-ups", "reps")
        session = next(item for item in history if item["session_id"] == session_id)
        self.assertEqual(session["source"], "manual")
        self.assertEqual(session["notes"], "After bouldering")
        self.assertEqual(session["result_value"], 9)

        corrected_at = datetime(2026, 12, 10, 19, 0)
        self.database.update_session(session_id, 11, "Corrected entry", corrected_at)
        corrected = next(
            item for item in self.database.get_task_result_history("Pull-ups", "reps")
            if item["session_id"] == session_id
        )
        self.assertEqual(corrected["result_value"], 11)
        self.assertEqual(corrected["notes"], "Corrected entry")
        self.assertEqual(corrected["completed_at"], corrected_at.isoformat(timespec="seconds"))

        self.database.delete_session(session_id)
        self.assertFalse(any(
            item["session_id"] == session_id
            for item in self.database.get_task_result_history("Pull-ups", "reps")
        ))

    def test_task_goals_track_best_weekly_total_and_weekly_sessions(self) -> None:
        task = next(task for task in self.database.get_all_tasks() if task["name"] == "Pull-ups")
        monday = datetime(2026, 12, 7, 12, 0)
        self.database.add_manual_session(int(task["id"]), 8, monday)
        self.database.add_manual_session(int(task["id"]), 12, datetime(2026, 12, 9, 12, 0))

        self.database.set_task_goal(int(task["id"]), "best", 15)
        self.assertEqual(self.database.get_task_goal_progress(int(task["id"]), "best", datetime(2026, 12, 10)), 12)
        self.database.set_task_goal(int(task["id"]), "weekly_total", 30)
        self.assertEqual(self.database.get_task_goal_progress(int(task["id"]), "weekly_total", datetime(2026, 12, 10)), 20)
        self.database.set_task_goal(int(task["id"]), "weekly_sessions", 3)
        self.assertEqual(self.database.get_task_goal_progress(int(task["id"]), "weekly_sessions", datetime(2026, 12, 10)), 2)
        self.assertEqual(self.database.get_task_goals()[0]["goal_type"], "weekly_sessions")
        self.database.delete_task_goal(int(task["id"]))
        self.assertEqual(self.database.get_task_goals(), [])

    def test_recent_completed_activities_include_manual_and_unlogged_reminders(self) -> None:
        task = next(task for task in self.database.get_enabled_tasks() if task.name == "Pull-ups")
        day = date(2026, 12, 10)
        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 1, 60, [],
            [ScheduledTask(datetime(2026, 12, 10, 12), task)],
        )
        reminder_id = int(self.database.get_reminders(day)[0]["id"])
        self.database.update_reminder(reminder_id, "complete", now=datetime(2026, 12, 10, 12, 5))
        self.database.add_manual_session(int(task.id), 7, datetime(2026, 12, 10, 13, 0))
        recent = self.database.get_recent_completed_activities(datetime(2026, 12, 10, 11, 0))
        self.assertEqual(len(recent), 2)
        self.assertTrue(all(item["recovery_group"] == "upper body" for item in recent))

    def test_recovery_settings_are_saved_for_tasks_and_reminders(self) -> None:
        task_id = self.database.add_task(
            "Dead hang", "Hang from a bar", "Strength", 2, 1.0, "seconds", "upper body", 12
        )
        task = next(item for item in self.database.get_all_tasks() if item["id"] == task_id)
        self.assertEqual(task["recovery_group"], "upper body")
        self.assertEqual(task["recovery_hours"], 12)
        enabled_task = next(task for task in self.database.get_enabled_tasks() if task.id == task_id)
        day = date(2026, 12, 10)
        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 1, 60, [],
            [ScheduledTask(datetime(2026, 12, 10, 12), enabled_task)],
        )
        reminder = self.database.get_reminders(day)[0]
        self.assertEqual(reminder["recovery_group"], "upper body")
        self.assertEqual(reminder["recovery_hours"], 12)

    def test_previous_version_results_are_migrated_into_activity_sessions(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "performance_legacy.db"
        with closed_sqlite_connection(legacy_path) as connection:
            connection.executescript(
                """
                CREATE TABLE daily_plans (
                    plan_date TEXT PRIMARY KEY, day_start INTEGER NOT NULL,
                    day_end INTEGER NOT NULL, task_count INTEGER NOT NULL,
                    min_gap_minutes INTEGER NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE busy_periods (
                    id INTEGER PRIMARY KEY, plan_date TEXT NOT NULL,
                    start_minute INTEGER NOT NULL, end_minute INTEGER NOT NULL,
                    label TEXT NOT NULL DEFAULT 'Busy'
                );
                CREATE TABLE task_templates (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                    category TEXT NOT NULL, duration_minutes INTEGER NOT NULL,
                    weight REAL NOT NULL DEFAULT 1.0, tracking_unit TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE reminders (
                    id INTEGER PRIMARY KEY, plan_date TEXT NOT NULL, scheduled_at TEXT NOT NULL,
                    template_id INTEGER, name TEXT NOT NULL, description TEXT NOT NULL,
                    category TEXT NOT NULL, duration_minutes INTEGER NOT NULL,
                    tracking_unit TEXT NOT NULL DEFAULT '', result_value REAL,
                    status TEXT NOT NULL DEFAULT 'pending', snoozed_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL, completed_at TEXT, last_notified_at TEXT
                );
                INSERT INTO daily_plans VALUES
                    ('2026-12-10', 480, 1320, 1, 60, '2026-12-10T08:00:00');
                INSERT INTO task_templates VALUES
                    (1, 'Pull-ups', 'A set of pull-ups', 'upper body', 2, 1.0, 'reps', 1);
                INSERT INTO reminders VALUES
                    (1, '2026-12-10', '2026-12-10T12:00:00', 1, 'Pull-ups',
                     'A set of pull-ups', 'upper body', 2, 'reps', 10, 'completed', 0,
                     '2026-12-10T08:00:00', '2026-12-10T12:05:00', NULL);
                """
            )

        upgraded = Database(legacy_path)
        history = upgraded.get_task_result_history("Pull-ups", "reps")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["result_value"], 10)
        self.assertEqual(history[0]["source"], "reminder")
        self.assertEqual(history[0]["recovery_group"], "upper body")
        self.assertEqual(history[0]["recovery_hours"], 8)
        Database(legacy_path)  # Launching again must not import the same reminder twice.
        self.assertEqual(len(upgraded.get_task_result_history("Pull-ups", "reps")), 1)

    def test_task_rename_keeps_previous_session_history_together(self) -> None:
        task = next(item for item in self.database.get_all_tasks() if item["name"] == "Pull-ups")
        session_id = self.database.add_manual_session(int(task["id"]), 8, datetime(2026, 12, 10, 12, 0))
        self.database.update_task(
            int(task["id"]), "Strict pull-ups", task["description"], task["category"],
            task["duration_minutes"], task["weight"], task["tracking_unit"],
            task["recovery_group"], task["recovery_hours"],
        )
        summaries = self.database.get_tracked_task_summaries()
        summary = next(item for item in summaries if item["task_template_id"] == task["id"])
        self.assertEqual(summary["name"], "Strict pull-ups")
        history = self.database.get_task_result_history(
            summary["name"], summary["tracking_unit"], summary["task_template_id"]
        )
        self.assertEqual([item["session_id"] for item in history], [session_id])


if __name__ == "__main__":
    unittest.main()



    def test_add_custom_daily_reminder_without_saving_template(self):
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 2, 60, [], []
        )

        reminder_id = self.database.add_daily_reminder(
            day,
            name="Stretching",
            description="A short stretching break.",
            category="Mobility",
            duration_minutes=5,
            now=now,
        )

        reminder = self.database.get_reminder(reminder_id)

        self.assertEqual(reminder["name"], "Stretching")
        self.assertEqual(reminder["status"], "pending")
        self.assertIsNone(reminder["template_id"])
        self.assertGreater(
            datetime.fromisoformat(reminder["scheduled_at"]), now
        )

        self.assertFalse(any(
            task["name"] == "Stretching"
            for task in self.database.get_all_tasks()
        ))

    def test_add_custom_daily_reminder_can_save_template(self):
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 2, 60, [], []
        )

        reminder_id = self.database.add_daily_reminder(
            day,
            name="Meditation",
            description="Take a few minutes to meditate.",
            category="Wellbeing",
            duration_minutes=10,
            save_as_task=True,
            now=now,
        )

        reminder = self.database.get_reminder(reminder_id)

        self.assertIsNotNone(reminder["template_id"])
        self.assertTrue(any(
            task["id"] == reminder["template_id"]
            and task["name"] == "Meditation"
            for task in self.database.get_all_tasks()
        ))

    def test_add_existing_task_as_daily_reminder(self):
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 2, 60, [], []
        )

        task = next(
            task for task in self.database.get_enabled_tasks()
            if task.name == "Pull-ups"
        )

        reminder_id = self.database.add_daily_reminder(
            day,
            task_template_id=int(task.id),
            now=now,
        )

        reminder = self.database.get_reminder(reminder_id)

        self.assertEqual(reminder["template_id"], task.id)
        self.assertEqual(reminder["name"], "Pull-ups")
        self.assertEqual(reminder["tracking_unit"], "reps")

    def test_add_daily_reminder_rejects_busy_time(self):
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 2, 60,
            [BusyPeriod(12 * 60, 13 * 60, "Appointment")],
            [],
        )

        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.database.add_daily_reminder(
                day,
                name="Stretching",
                description="Stretch.",
                category="Mobility",
                duration_minutes=5,
                scheduled_at=datetime(2026, 12, 10, 12, 15),
                now=now,
            )

    def test_edit_daily_reminder_preserves_id_and_updates_details(self):
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 2, 60, [], []
        )

        reminder_id = self.database.add_daily_reminder(
            day,
            name="Stretching",
            description="Old description.",
            category="Mobility",
            duration_minutes=5,
            scheduled_at=datetime(2026, 12, 10, 10, 0),
            now=now,
        )

        self.database.edit_daily_reminder(
            reminder_id,
            name="Longer stretching",
            description="Updated description.",
            category="Mobility",
            duration_minutes=10,
            scheduled_at=datetime(2026, 12, 10, 11, 0),
            now=now,
        )

        reminder = self.database.get_reminder(reminder_id)

        self.assertEqual(reminder["id"], reminder_id)
        self.assertEqual(reminder["name"], "Longer stretching")
        self.assertEqual(reminder["description"], "Updated description.")
        self.assertEqual(reminder["scheduled_at"], "2026-12-10T11:00:00")

    def test_restore_skipped_reminder_finds_valid_time(self):
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        task = next(
            task for task in self.database.get_enabled_tasks()
            if task.name == "Pull-ups"
        )

        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 1, 60, [],
            [ScheduledTask(datetime(2026, 12, 10, 10, 0), task)],
        )

        reminder_id = int(self.database.get_reminders(day)[0]["id"])
        self.database.update_reminder(reminder_id, "skip", now)

        restored_at = self.database.restore_skipped_reminder(
            reminder_id, now
        )

        reminder = self.database.get_reminder(reminder_id)

        self.assertEqual(reminder["status"], "pending")
        self.assertEqual(
            datetime.fromisoformat(reminder["scheduled_at"]),
            restored_at,
        )
        self.assertGreater(restored_at, now)

    def test_restore_skipped_reminder_rejects_when_no_time_available(self):
        day = date(2026, 12, 10)
        now = datetime(2026, 12, 10, 8, 0)

        task = next(
            task for task in self.database.get_enabled_tasks()
            if task.name == "Pull-ups"
        )

        self.database.save_day_plan(
            day, 8 * 60, 22 * 60, 1, 60, [],
            [ScheduledTask(datetime(2026, 12, 10, 10, 0), task)],
        )

        reminder_id = int(self.database.get_reminders(day)[0]["id"])
        self.database.update_reminder(reminder_id, "skip", now)

        self.database.reschedule_day_plan(
            day, 8 * 60, 10 * 60, 1, 60, [],
            [ScheduledTask(datetime(2026, 12, 10, 9, 0), task)],
        )

        with self.assertRaisesRegex(ValueError, "no suitable time"):
            self.database.restore_skipped_reminder(
                reminder_id, now
            )
