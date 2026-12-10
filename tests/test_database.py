from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from database import Database
from scheduler import BusyPeriod, ScheduledTask
from tasks import Task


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
        with sqlite3.connect(legacy_path) as connection:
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


if __name__ == "__main__":
    unittest.main()
