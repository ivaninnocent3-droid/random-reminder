"""Availability-aware random task scheduling."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime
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
    tasks: Sequence[Task], count: int, rng: random.Random
) -> list[Task]:
    """Choose tasks without repetition where possible, preferring category variety."""
    if count <= 0 or not tasks:
        return []

    remaining = list(tasks)
    chosen: list[Task] = []
    while remaining and len(chosen) < count:
        previous_category = chosen[-1].category if chosen else None
        varied = [task for task in remaining if task.category != previous_category]
        pool = varied or remaining
        weights = [max(0.01, float(task.weight)) for task in pool]
        selected = rng.choices(pool, weights=weights, k=1)[0]
        chosen.append(selected)
        remaining.remove(selected)
    return chosen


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

    selected_tasks = choose_tasks(tasks, task_count, rng)
    if not selected_tasks:
        return []

    required_gap = max(1, min_gap_minutes)

    # Try the full requested count first, then progressively fewer tasks if needed.
    for wanted in range(len(selected_tasks), 0, -1):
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
                    candidates.extend(range(first, latest_start + 1, granularity_minutes))
            if not candidates:
                possible = False
                break
            candidates_by_index[index] = candidates

        if not possible:
            continue

        # Most constrained tasks are placed first; ties are randomised on each try.
        for _attempt in range(max_attempts):
            task_order = list(range(len(subset)))
            rng.shuffle(task_order)
            task_order.sort(key=lambda index: len(candidates_by_index[index]))
            assigned: dict[int, int] = {}
            success = True

            for task_index in task_order:
                available = [
                    minute
                    for minute in candidates_by_index[task_index]
                    if all(abs(minute - other) >= required_gap for other in assigned.values())
                ]
                if not available:
                    success = False
                    break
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
                return sorted(result, key=lambda item: item.scheduled_at)

    return []
