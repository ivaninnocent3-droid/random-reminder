"""Availability-aware random task scheduling."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable, Sequence

from tasks import Task


@dataclass(frozen=True)
class BusyPeriod:
    start_minute: int
    end_minute: int
    label: str = "Busy"


@dataclass(frozen=True)
class ScheduledTask:
    scheduled_at: datetime
    task: Task


def parse_time(value: str) -> int:
    """Parse HH:MM into minutes after midnight, with clear validation."""
    try:
        parts = value.strip().split(":")
        if len(parts) != 2:
            raise ValueError
        hour, minute = (int(part) for part in parts)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
        return hour * 60 + minute
    except (ValueError, TypeError):
        raise ValueError(f"'{value}' is not a valid 24-hour time. Use HH:MM, for example 09:30.") from None


def format_time(minutes_after_midnight: int) -> str:
    hour, minute = divmod(minutes_after_midnight, 60)
    return f"{hour:02d}:{minute:02d}"


def merge_busy_periods(
    busy_periods: Iterable[BusyPeriod], day_start: int, day_end: int
) -> list[tuple[int, int]]:
    """Clip and merge overlapping busy periods within the chosen day window."""
    clipped: list[tuple[int, int]] = []
    for period in busy_periods:
        start = max(day_start, period.start_minute)
        end = min(day_end, period.end_minute)
        if start < end:
            clipped.append((start, end))

    clipped.sort()
    merged: list[list[int]] = []
    for start, end in clipped:
        if not merged or start > merged[-1][1]:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return [(start, end) for start, end in merged]


def available_intervals(
    day_start: int, day_end: int, busy_periods: Iterable[BusyPeriod]
) -> list[tuple[int, int]]:
    """Return the free intervals inside the user's active day."""
    if not 0 <= day_start < day_end <= 24 * 60:
        raise ValueError("The day must start before it ends and stay within 00:00–24:00.")

    merged = merge_busy_periods(busy_periods, day_start, day_end)
    free: list[tuple[int, int]] = []
    cursor = day_start
    for start, end in merged:
        if cursor < start:
            free.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < day_end:
        free.append((cursor, day_end))
    return free


def choose_tasks(
    tasks: Sequence[Task],
    count: int,
    rng: random.Random,
    *,
    prioritise_importance: bool = False,
) -> list[Task]:
    """Choose tasks without repetition, balancing importance and variety.

    The task list uses smaller priority numbers for more important activities.
    Normal daily plans use priority as a probability bias; a reschedule uses a
    strict priority-first order so the most important eligible activities win
    when the remaining day cannot fit everything.
    """
    if count <= 0 or not tasks:
        return []

    remaining = list(tasks)
    chosen: list[Task] = []
    while remaining and len(chosen) < count:
        previous_category = chosen[-1].category if chosen else None

        if prioritise_importance:
            highest_priority = min(int(getattr(task, "priority", 100)) for task in remaining)
            priority_pool = [
                task for task in remaining
                if int(getattr(task, "priority", 100)) == highest_priority
            ]
            # Prefer the top-ranked activities, while still falling back to a
            # lower-ranked activity when every remaining top-ranked option would
            # violate an existing recovery window.
            varied = [task for task in priority_pool if task.category != previous_category]
            top_pool = varied or priority_pool

            def recovery_compatible(task: Task) -> bool:
                return (
                    not task.recovery_group or task.recovery_hours <= 0
                    or all(
                        chosen_task.recovery_group.casefold() != task.recovery_group.casefold()
                        or max(chosen_task.recovery_hours, task.recovery_hours) <= 0
                        for chosen_task in chosen
                    )
                )

            recovery_top = [task for task in top_pool if recovery_compatible(task)]
            if recovery_top:
                pool = recovery_top
            else:
                lower_ranked = [task for task in remaining if task not in priority_pool]
                varied_fallback = [task for task in lower_ranked if task.category != previous_category]
                fallback_pool = varied_fallback or lower_ranked
                recovery_fallback = [task for task in fallback_pool if recovery_compatible(task)]
                pool = recovery_fallback or top_pool
            weights = [max(0.01, float(task.weight)) for task in pool]
        else:
            varied = [task for task in remaining if task.category != previous_category]
            if not varied:
                varied = remaining
            # Prefer not to select two exercises that train the same recovery group
            # when another activity is available. Placement still permits same-group
            # tasks when their configured recovery gap genuinely fits.
            recovery_varied = [
                task for task in varied
                if not task.recovery_group or task.recovery_hours <= 0
                or all(
                    chosen_task.recovery_group.casefold() != task.recovery_group.casefold()
                    or max(chosen_task.recovery_hours, task.recovery_hours) <= 0
                    for chosen_task in chosen
                )
            ]
            pool = recovery_varied or varied
            highest_priority = min(int(getattr(task, "priority", 100)) for task in pool)
            weights = [
                max(0.01, float(task.weight)) /
                (1.0 + max(0, int(getattr(task, "priority", 100)) - highest_priority) / 500.0)
                for task in pool
            ]

        selected = rng.choices(pool, weights=weights, k=1)[0]
        chosen.append(selected)
        remaining.remove(selected)
    return chosen


def _session_conflicts(task: Task, at: datetime, recent_sessions: Sequence[dict]) -> bool:
    """Return True when recent completed work is still inside this task's recovery window."""
    if not task.recovery_group or task.recovery_hours <= 0:
        return False
    group = task.recovery_group.strip().casefold()
    for session in recent_sessions:
        if str(session.get("recovery_group", "")).strip().casefold() != group:
            continue
        completed_raw = session.get("completed_at")
        if not completed_raw:
            continue
        try:
            completed_at = completed_raw if isinstance(completed_raw, datetime) else datetime.fromisoformat(str(completed_raw))
        except (TypeError, ValueError):
            continue
        if completed_at > at:
            continue
        session_hours = float(session.get("recovery_hours") or 0.0)
        recovery_hours = max(float(task.recovery_hours), session_hours)
        if at - completed_at < timedelta(hours=recovery_hours):
            return True
    return False


def _tasks_conflict(first: Task, first_minute: int, second: Task, second_minute: int) -> bool:
    """Check recovery spacing between two proposed reminders on the same day."""
    if not first.recovery_group or first.recovery_group.casefold() != second.recovery_group.casefold():
        return False
    recovery_minutes = int(max(first.recovery_hours, second.recovery_hours) * 60)
    return recovery_minutes > 0 and abs(first_minute - second_minute) < recovery_minutes

def _free_time_position(
    minute: float,
    free: Sequence[tuple[int, int]],
) -> float:
    """Convert a clock time into elapsed time across only available intervals.

    Busy periods are removed from the timeline. For example, 09:00–10:00
    followed by 16:00–18:00 is treated as three hours of available time,
    rather than nine hours of clock time.
    """
    elapsed = 0.0

    for start, end in free:
        if start <= minute <= end:
            return elapsed + minute - start

        elapsed += end - start

    raise ValueError(f"Time {minute} is outside the available intervals.")


def _schedule_spread_score(
    result: Sequence[ScheduledTask],
    free: Sequence[tuple[int, int]],
) -> float:
    """Score how evenly reminders cover the available time.

    Each reminder is represented by its midpoint. The ideal positions are
    evenly distributed across all available time, including the edges.
    Higher scores represent better distribution.
    """
    if not result:
        return float("-inf")

    total_available = sum(end - start for start, end in free)

    positions = sorted(
        _free_time_position(
            item.scheduled_at.hour * 60
            + item.scheduled_at.minute
            + max(1, item.task.duration_minutes) / 2,
            free,
        )
        for item in result
    )

    ideal_positions = [
        (index + 0.5) * total_available / len(positions)
        for index in range(len(positions))
    ]

    squared_errors = [
        (actual - ideal) ** 2
        for actual, ideal in zip(positions, ideal_positions)
    ]

    return -sum(squared_errors) / len(squared_errors)


def generate_schedule(
    plan_date: date,
    day_start: int,
    day_end: int,
    busy_periods: Sequence[BusyPeriod],
    tasks: Sequence[Task],
    task_count: int = 4,
    min_gap_minutes: int = 60,
    *,
    rng: random.Random | None = None,
    granularity_minutes: int = 5,
    max_attempts: int = 300,
    recent_sessions: Sequence[dict] = (),
    prioritise_importance: bool = False,
) -> list[ScheduledTask]:
    """Generate a random schedule that respects availability and recovery.

    The scheduler:
    - Distributes reminders across the complete available day.
    - Treats busy periods as removed time when measuring distribution.
    - Explores alternative task combinations before reducing the count.
    - Prefers higher-priority tasks when rescheduling.
    - Uses bounded randomised attempts to keep scheduling responsive.
    """
    if rng is None:
        rng = random.Random()

    if task_count < 0:
        raise ValueError("Task count cannot be negative.")

    if min_gap_minutes < 0:
        raise ValueError("Minimum gap cannot be negative.")

    if granularity_minutes <= 0:
        raise ValueError("Time granularity must be positive.")

    if max_attempts <= 0:
        raise ValueError("Search attempts must be positive.")

    if not tasks or task_count == 0:
        return []

    free = available_intervals(day_start, day_end, busy_periods)

    if not free:
        return []

    day_origin = datetime.combine(plan_date, datetime.min.time())

    # ---------------------------------------------------------
    # Build the possible start times for every task.
    # This only needs to be done once because availability and
    # recent activity do not change during schedule generation.
    # ---------------------------------------------------------

    available_tasks: list[Task] = []

    candidate_lookup: dict[int, list[int]] = {}
    position_lookup: dict[int, dict[int, float]] = {}

    for task in tasks:
        duration = max(1, task.duration_minutes)
        candidates: list[int] = []

        for free_start, free_end in free:
            first = (
                (free_start + granularity_minutes - 1)
                // granularity_minutes
            ) * granularity_minutes

            latest_start = free_end - duration

            if first > latest_start:
                continue

            for minute in range(
                first,
                latest_start + 1,
                granularity_minutes,
            ):
                at = day_origin + timedelta(minutes=minute)

                if not _session_conflicts(task, at, recent_sessions):
                    candidates.append(minute)

        if candidates:
            task_key = id(task)

            available_tasks.append(task)
            candidate_lookup[task_key] = candidates

            # Precalculate where each possible reminder falls on the
            # available-time timeline.
            position_lookup[task_key] = {
                minute: _free_time_position(
                    minute + duration / 2,
                    free,
                )
                for minute in candidates
            }

    if not available_tasks:
        return []

    total_available_minutes = sum(
        end - start for start, end in free
    )

    required_gap = max(1, min_gap_minutes)

    # Try the requested number first, then progressively fewer tasks.
    for wanted in range(
        min(task_count, len(available_tasks)),
        0,
        -1,
    ):
        best_result: list[ScheduledTask] = []
        best_spread_score = float("-inf")
        best_priority_key: tuple[int, ...] | None = None

        # Each attempt can explore a different combination of tasks.
        for attempt in range(max_attempts):

            # The first attempt uses strict priority-based selection.
            # Subsequent attempts explore weighted alternatives, allowing
            # other combinations to be considered if the first is infeasible.
            subset = choose_tasks(
                available_tasks,
                wanted,
                rng,
                prioritise_importance=(
                    prioritise_importance and attempt == 0
                ),
            )

            if len(subset) != wanted:
                continue

            # When rescheduling, retain the importance order.
            # Python's stable sort preserves the random ordering of ties.
            if prioritise_importance:
                subset.sort(
                    key=lambda task: int(
                        getattr(task, "priority", 100)
                    )
                )

                priority_key = tuple(
                    int(getattr(task, "priority", 100))
                    for task in subset
                )
            else:
                priority_key = ()

            candidates_by_index = {
                index: candidate_lookup[id(task)]
                for index, task in enumerate(subset)
            }

            # -------------------------------------------------
            # Decide which task to place first.
            # -------------------------------------------------

            task_order = list(range(len(subset)))

            if prioritise_importance:
                task_order.sort(
                    key=lambda index: (
                        int(
                            getattr(
                                subset[index],
                                "priority",
                                100,
                            )
                        ),
                        len(candidates_by_index[index]),
                    )
                )

                priority_order = sorted(
                    range(len(subset)),
                    key=lambda index: int(
                        getattr(
                            subset[index],
                            "priority",
                            100,
                        )
                    ),
                )

                # Higher-priority tasks receive earlier target positions.
                slot_by_task = [0] * wanted

                for slot, task_index in enumerate(priority_order):
                    slot_by_task[task_index] = slot

            else:
                # For normal schedules, randomly assign tasks to target
                # positions so that the task ordering varies.
                task_order.sort(
                    key=lambda index: len(
                        candidates_by_index[index]
                    )
                )

                slot_by_task = list(range(wanted))
                rng.shuffle(slot_by_task)

            # -------------------------------------------------
            # Attempt to place every selected task.
            # -------------------------------------------------

            assigned: dict[int, int] = {}
            success = True

            for task_index in task_order:
                task = subset[task_index]

                available = [
                    minute
                    for minute in candidates_by_index[task_index]
                    if all(
                        abs(minute - other) >= required_gap
                        and not _tasks_conflict(
                            task,
                            minute,
                            subset[other_index],
                            other,
                        )
                        for other_index, other in assigned.items()
                    )
                ]

                if not available:
                    success = False
                    break

                # Give this task an evenly distributed target position.
                target_position = (
                    (slot_by_task[task_index] + 0.5)
                    * total_available_minutes
                    / wanted
                )

                task_positions = position_lookup[id(task)]

                # Prefer times closest to the target position, but retain
                # some randomness by choosing from the nearest candidates.
                ranked = sorted(
                    available,
                    key=lambda minute: abs(
                        task_positions[minute] - target_position
                    ),
                )

                selection_window = ranked[
                    :min(12, len(ranked))
                ]

                assigned[task_index] = rng.choice(selection_window)

            if not success:
                continue

            # -------------------------------------------------
            # Build and score the completed schedule.
            # -------------------------------------------------

            result = [
                ScheduledTask(
                    day_origin + timedelta(minutes=minute),
                    subset[index],
                )
                for index, minute in assigned.items()
            ]

            result.sort(
                key=lambda item: item.scheduled_at
            )

            spread_score = _schedule_spread_score(
                result,
                free,
            )

            # When rescheduling, importance takes precedence over
            # distribution. Among equally important combinations,
            # choose the most evenly distributed schedule.
            better = not best_result

            if best_result:
                if (
                    prioritise_importance
                    and priority_key != best_priority_key
                ):
                    better = priority_key < best_priority_key
                else:
                    better = spread_score > best_spread_score

            if better:
                best_result = result
                best_spread_score = spread_score
                best_priority_key = priority_key

        # Return the best schedule for the largest feasible task count.
        if best_result:
            return best_result

    return []