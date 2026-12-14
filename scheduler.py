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
    """Generate a random schedule that avoids busy periods and minimum-gap conflicts.

    Candidate reminder times are considered in five-minute increments by default.
    A bounded randomised search keeps setup responsive even when the requested
    count cannot fit. In that case the largest smaller schedule found is returned.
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

    # Keep only activities that have at least one feasible candidate time after
    # accounting for recently completed work and their recovery requirements.
    available_tasks: list[Task] = []
    for task in tasks:
        duration = max(1, task.duration_minutes)
        has_candidate = False
        for free_start, free_end in free:
            first = ((free_start + granularity_minutes - 1) // granularity_minutes) * granularity_minutes
            latest_start = free_end - duration
            if first > latest_start:
                continue
            for minute in range(first, latest_start + 1, granularity_minutes):
                at = datetime.combine(plan_date, datetime.min.time()).replace(
                    hour=minute // 60, minute=minute % 60
                )
                if not _session_conflicts(task, at, recent_sessions):
                    has_candidate = True
                    break
            if has_candidate:
                break
        if has_candidate:
            available_tasks.append(task)

    selected_tasks = choose_tasks(
        available_tasks, task_count, rng, prioritise_importance=prioritise_importance
    )
    if not selected_tasks:
        return []

    required_gap = max(1, min_gap_minutes)
    best_result: list[ScheduledTask] = []
    best_spread_score = float("-inf")

    # Try the full requested count first, then progressively fewer tasks if needed.
    for wanted in range(len(selected_tasks), 0, -1):
        best_result = []
        best_spread_score = float("-inf")
        subset = selected_tasks[:wanted]
        candidates_by_index: dict[int, list[int]] = {}
        possible = True

        for index, task in enumerate(subset):
            duration = max(1, task.duration_minutes)
            candidates: list[int] = []
            for free_start, free_end in free:
                first = ((free_start + granularity_minutes - 1) // granularity_minutes) * granularity_minutes
                latest_start = free_end - duration
                if first <= latest_start:
                    candidates.extend(
                        minute for minute in range(first, latest_start + 1, granularity_minutes)
                        if not _session_conflicts(
                            task,
                            datetime.combine(plan_date, datetime.min.time()).replace(
                                hour=minute // 60, minute=minute % 60
                            ),
                            recent_sessions,
                        )
                    )
            if not candidates:
                possible = False
                break
            candidates_by_index[index] = candidates

        if not possible:
            continue

        # For a reschedule, higher-importance tasks are placed first. Otherwise,
        # place the most constrained tasks first to maximise the number that fit.
        for _attempt in range(max_attempts):
            task_order = list(range(len(subset)))
            rng.shuffle(task_order)
            if prioritise_importance:
                task_order.sort(
                    key=lambda index: (
                        int(getattr(subset[index], "priority", 100)),
                        len(candidates_by_index[index]),
                    )
                )
            else:
                task_order.sort(key=lambda index: len(candidates_by_index[index]))
            assigned: dict[int, int] = {}
            success = True

            for task_index in task_order:
                available = [
                    minute
                    for minute in candidates_by_index[task_index]
                    if all(
                        abs(minute - other) >= required_gap
                        and not _tasks_conflict(subset[task_index], minute, subset[other_index], other)
                        for other_index, other in assigned.items()
                    )
                ]
                if not available:
                    success = False
                    break
                if prioritise_importance:
                    # Give higher-ranked tasks an earlier window, while retaining
                    # some randomness instead of always choosing the first slot.
                    early_window = available[:max(1, min(12, (len(available) + 3) // 4))]
                    assigned[task_index] = rng.choice(early_window)
                else:
                    assigned[task_index] = rng.choice(available)

            if success:
                result = [
                    ScheduledTask(
                        datetime.combine(plan_date, datetime.min.time()).replace(
                            hour=minute // 60, minute=minute % 60
                        ),
                        subset[index],
                    )
                    for index, minute in assigned.items()
                ]
                result.sort(key=lambda item: item.scheduled_at)

                # Measure how evenly the reminders are distributed.
                times = [
                    item.scheduled_at.hour * 60 + item.scheduled_at.minute
                    for item in result
                ]

                if len(times) == 1:
                    spread_score = 0
                else:
                    gaps = [
                        times[i + 1] - times[i]
                        for i in range(len(times) - 1)
                    ]

                    average_gap = sum(gaps) / len(gaps)
                    variance = sum(
                        (gap - average_gap) ** 2 for gap in gaps
                    ) / len(gaps)

                    spread_score = -variance

                if spread_score > best_spread_score:
                    best_spread_score = spread_score
                    best_result = result

        if best_result:
            return best_result

    return best_result
