"""Default task definitions used to seed a new installation."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Task:
    id: int | None
    name: str
    description: str
    category: str
    duration_minutes: int = 5
    weight: float = 1.0
    tracking_unit: str = ""
    recovery_group: str = ""
    recovery_hours: float = 0.0
    priority: int = 100  # Smaller numbers are more important.


DEFAULT_TASKS: tuple[Task, ...] = (
    Task(None, "Pull-ups", "Do a comfortable set of pull-ups. Stop with 1–2 good reps left rather than repeatedly training to failure.", "upper body", 2, 1.0, "reps", "upper body", 8.0),
    Task(None, "Press-ups", "Do a controlled set of press-ups, leaving a little energy in reserve.", "upper body", 2, 1.0, "reps", "upper body", 8.0),
    Task(None, "Bodyweight squats", "Do a comfortable set of bodyweight squats with controlled form.", "lower body", 2, 1.0, "reps", "lower body", 8.0),
    Task(None, "Plank", "Hold a plank with good form. Stop before your form starts to break down.", "core", 2, 0.8, "seconds", "core", 4.0),
    Task(None, "Mobility break", "Spend five minutes moving your shoulders, hips and back gently.", "movement", 5, 1.0, "minutes"),
    Task(None, "Short walk", "Get up and walk for ten minutes, preferably away from your desk.", "movement", 10, 1.0, "minutes"),
    Task(None, "Read", "Read a book or a useful article for ten minutes.", "learning", 10, 0.8, "minutes"),
    Task(None, "Learn something", "Spend ten minutes learning something you've been meaning to look into.", "learning", 10, 0.8, "minutes"),
    Task(None, "Tidy one small area", "Spend five minutes clearing your desk or sorting one small area.", "productivity", 5, 0.8, "minutes"),
    Task(None, "Drink some water", "Take a moment to drink some water and have a quick break.", "wellbeing", 1, 0.6, "glasses"),
)
