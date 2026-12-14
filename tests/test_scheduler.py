from __future__ import annotations

from unittest.mock import patch
import random
import unittest
from datetime import date

from scheduler import BusyPeriod, available_intervals, generate_schedule, parse_time
from tasks import Task


class SchedulerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks = [
            Task(1, "Pull-ups", "A set", "upper body", 2, 1.0),
            Task(2, "Walk", "A walk", "movement", 10, 1.0),
            Task(3, "Read", "Read", "learning", 10, 1.0),
            Task(4, "Squats", "Squats", "lower body", 2, 1.0),
            Task(5, "Plank", "Plank", "core", 2, 1.0),
        ]

    def test_parse_time(self) -> None:
        self.assertEqual(parse_time("09:30"), 570)
        with self.assertRaises(ValueError):
            parse_time("25:00")

    def test_available_intervals_merge_overlapping_busy_periods(self) -> None:
        periods = [BusyPeriod(10 * 60, 11 * 60), BusyPeriod(10 * 60 + 30, 12 * 60)]
        self.assertEqual(
            available_intervals(8 * 60, 14 * 60, periods),
            [(8 * 60, 10 * 60), (12 * 60, 14 * 60)],
        )

    def test_schedule_respects_busy_periods_and_minimum_gap(self) -> None:
        busy = [BusyPeriod(10 * 60, 12 * 60, "Lecture"), BusyPeriod(15 * 60, 16 * 60, "Work")]
        result = generate_schedule(
            date(2026, 12, 10),
            8 * 60,
            22 * 60,
            busy,
            self.tasks,
            task_count=4,
            min_gap_minutes=60,
            rng=random.Random(42),
        )
        self.assertEqual(len(result), 4)
        minutes = [item.scheduled_at.hour * 60 + item.scheduled_at.minute for item in result]
        self.assertTrue(all(not (10 * 60 <= value < 12 * 60) for value in minutes))
        self.assertTrue(all(not (15 * 60 <= value < 16 * 60) for value in minutes))
        self.assertTrue(all(b - a >= 60 for a, b in zip(minutes, minutes[1:])))

    def test_task_duration_fits_in_free_interval(self) -> None:
        tasks = [Task(10, "Walk", "Walk", "movement", 10, 1.0)]
        result = generate_schedule(
            date(2026, 12, 10),
            9 * 60,
            10 * 60,
            [BusyPeriod(9 * 60 + 20, 9 * 60 + 50)],
            tasks,
            task_count=1,
            min_gap_minutes=0,
            rng=random.Random(3),
        )
        self.assertEqual(len(result), 1)
        minute = result[0].scheduled_at.hour * 60 + result[0].scheduled_at.minute
        self.assertTrue(minute + 10 <= 9 * 60 + 20 or minute >= 9 * 60 + 50)

    def test_returns_a_smaller_schedule_for_extreme_spacing_without_hanging(self) -> None:
        result = generate_schedule(
            date(2026, 12, 10),
            8 * 60,
            22 * 60,
            [BusyPeriod(10 * 60, 12 * 60), BusyPeriod(14 * 60, 16 * 60)],
            self.tasks,
            task_count=5,
            min_gap_minutes=360,
            rng=random.Random(11),
            max_attempts=20,
        )
        self.assertGreaterEqual(len(result), 1)
        self.assertLess(len(result), 5)
        minutes = [item.scheduled_at.hour * 60 + item.scheduled_at.minute for item in result]
        self.assertTrue(all(b - a >= 360 for a, b in zip(minutes, minutes[1:])))

    def test_returns_smaller_schedule_when_day_is_too_short(self) -> None:
        tasks = [Task(1, "Task", "Task", "category", 1, 1.0)]
        result = generate_schedule(
            date(2026, 12, 10),
            9 * 60,
            10 * 60,
            [],
            tasks,
            task_count=4,
            min_gap_minutes=45,
            rng=random.Random(1),
        )
        self.assertLessEqual(len(result), 2)
        self.assertGreaterEqual(len(result), 1)


    def test_priority_first_schedule_selects_highest_importance_tasks_first(self) -> None:
        from tasks import Task

        high = Task(20, "Important", "Important", "productivity", 2, 1.0, priority=10)
        low = Task(21, "Optional", "Optional", "learning", 2, 1.0, priority=200)
        result = generate_schedule(
            date(2026, 12, 10), 8 * 60, 16 * 60, [], [low, high],
            task_count=2, min_gap_minutes=30, rng=random.Random(22),
            prioritise_importance=True,
        )
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].task.name, "Important")
        self.assertLess(result[0].scheduled_at, result[1].scheduled_at)


    def test_priority_first_falls_back_when_top_ranked_tasks_need_recovery(self) -> None:
        high_first = Task(40, "Pull-ups", "Pull-ups", "upper body", 2, 1.0, "reps", "upper body", 8.0, 1)
        high_second = Task(41, "Press-ups", "Press-ups", "upper body", 2, 1.0, "reps", "upper body", 8.0, 2)
        lower = Task(42, "Read", "Read", "learning", 5, 1.0, "minutes", "", 0.0, 3)
        result = generate_schedule(
            date(2026, 12, 10), 8 * 60, 14 * 60, [],
            [high_first, high_second, lower], task_count=2, min_gap_minutes=30,
            rng=random.Random(7), prioritise_importance=True,
        )
        self.assertEqual(len(result), 2)
        self.assertEqual({item.task.name for item in result}, {"Pull-ups", "Read"})

    def test_priority_first_selection_chooses_higher_rank_when_only_one_fits(self) -> None:
        high = Task(30, "Important", "Important", "productivity", 2, 1.0, priority=1)
        low = Task(31, "Optional", "Optional", "learning", 2, 1.0, priority=500)
        result = generate_schedule(
            date(2026, 12, 10), 8 * 60, 9 * 60, [], [low, high],
            task_count=1, min_gap_minutes=30, rng=random.Random(3),
            prioritise_importance=True,
        )
        self.assertEqual([item.task.name for item in result], ["Important"])

    def test_recent_completed_upper_body_work_blocks_same_group_tasks(self) -> None:
        tasks = [
            Task(1, "Pull-ups", "Pull-ups", "upper body", 2, 1.0, "reps", "upper body", 8.0),
            Task(2, "Squats", "Squats", "lower body", 2, 1.0, "reps", "lower body", 8.0),
        ]
        result = generate_schedule(
            date(2026, 12, 10), 8 * 60, 12 * 60, [], tasks,
            task_count=2, min_gap_minutes=30,
            rng=random.Random(12),
            recent_sessions=[{
                "recovery_group": "upper body",
                "recovery_hours": 8,
                "completed_at": "2026-12-10T07:00:00",
            }],
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].task.name, "Squats")

    def test_same_recovery_group_is_not_scheduled_twice_inside_recovery_window(self) -> None:
        tasks = [
            Task(1, "Pull-ups", "Pull-ups", "upper body", 2, 1.0, "reps", "upper body", 8.0),
            Task(2, "Press-ups", "Press-ups", "upper body", 2, 1.0, "reps", "upper body", 8.0),
        ]
        result = generate_schedule(
            date(2026, 12, 10), 8 * 60, 15 * 60, [], tasks,
            task_count=2, min_gap_minutes=30, rng=random.Random(5)
        )
        self.assertEqual(len(result), 1)

    def test_recovery_rule_allows_task_after_required_period(self) -> None:
        task = Task(1, "Pull-ups", "Pull-ups", "upper body", 2, 1.0, "reps", "upper body", 6.0)
        result = generate_schedule(
            date(2026, 12, 10), 14 * 60, 18 * 60, [], [task],
            task_count=1, min_gap_minutes=30, rng=random.Random(4),
            recent_sessions=[{
                "recovery_group": "upper body",
                "recovery_hours": 6,
                "completed_at": "2026-12-10T07:00:00",
            }],
        )
        self.assertEqual(len(result), 1)

    def test_reschedule_spreads_reminders_across_full_remaining_day(self) -> None:
        """Rescheduling should not cluster everything near the beginning."""
        day_start = 16 * 60 + 40
        day_end = 23 * 60 + 59

        tasks = [
            Task(
                100 + priority,
                f"Task {priority}",
                "Test task",
                "general",
                2,
                1.0,
                priority=priority,
            )
            for priority in range(1, 6)
        ]

        result = generate_schedule(
            date(2026, 12, 14),
            day_start,
            day_end,
            [],
            tasks,
            task_count=5,
            min_gap_minutes=50,
            rng=random.Random(1),
            max_attempts=100,
            prioritise_importance=True,
        )

        self.assertEqual(len(result), 5)

        minutes = [
            item.scheduled_at.hour * 60
            + item.scheduled_at.minute
            for item in result
        ]

        available_length = day_end - day_start

        # The first reminder should not be pushed too far into the day.
        self.assertLessEqual(
            minutes[0],
            day_start + available_length * 0.25,
        )

        # The final reminder should not leave a huge empty period.
        self.assertGreaterEqual(
            minutes[-1],
            day_start + available_length * 0.75,
        )

        self.assertTrue(
            all(
                later - earlier >= 50
                for earlier, later in zip(
                    minutes,
                    minutes[1:],
                )
            )
        )

    def test_spreading_uses_available_time_around_busy_periods(self) -> None:
        """A long busy period should not distort reminder distribution."""
        tasks = [
            Task(
                200 + priority,
                f"Task {priority}",
                "Test task",
                "general",
                2,
                1.0,
                priority=priority,
            )
            for priority in range(1, 5)
        ]

        result = generate_schedule(
            date(2026, 12, 14),
            8 * 60,
            20 * 60,
            [
                BusyPeriod(
                    10 * 60,
                    16 * 60,
                    "Unavailable",
                )
            ],
            tasks,
            task_count=4,
            min_gap_minutes=60,
            rng=random.Random(2),
            max_attempts=100,
            prioritise_importance=True,
        )

        self.assertEqual(len(result), 4)

        minutes = [
            item.scheduled_at.hour * 60
            + item.scheduled_at.minute
            for item in result
        ]

        # At least one reminder should be before the busy period.
        self.assertTrue(
            any(minute < 10 * 60 for minute in minutes)
        )

        # Reminders should also be distributed through the later period.
        self.assertGreaterEqual(
            sum(minute >= 16 * 60 for minute in minutes),
            2,
        )

        self.assertGreater(minutes[-1], 18 * 60)

    def test_scheduler_retries_alternative_task_combinations(self) -> None:
        """A failed task combination should not immediately reduce the count."""
        long_a = Task(
            301,
            "Long A",
            "Long task",
            "general",
            40,
            1.0,
            priority=1,
        )

        long_b = Task(
            302,
            "Long B",
            "Long task",
            "general",
            40,
            1.0,
            priority=2,
        )

        short_task = Task(
            303,
            "Short task",
            "Short task",
            "general",
            1,
            1.0,
            priority=3,
        )

        selection_calls = 0

        def choose_combination(
            available_tasks,
            count,
            rng,
            *,
            prioritise_importance=False,
        ):
            nonlocal selection_calls
            selection_calls += 1

            # The first combination cannot fit both long tasks.
            if selection_calls == 1:
                return [long_a, long_b]

            # An alternative combination can fit both tasks.
            return [long_a, short_task]

        with patch(
            "scheduler.choose_tasks",
            side_effect=choose_combination,
        ):
            result = generate_schedule(
                date(2026, 12, 14),
                9 * 60,
                10 * 60 + 10,
                [],
                [long_a, long_b, short_task],
                task_count=2,
                min_gap_minutes=60,
                rng=random.Random(4),
                max_attempts=50,
                prioritise_importance=True,
            )

        self.assertGreater(selection_calls, 1)
        self.assertEqual(len(result), 2)

        self.assertEqual(
            {item.task.name for item in result},
            {"Long A", "Short task"},
        )




if __name__ == "__main__":
    unittest.main()
