"""Tkinter windows for daily setup, the dashboard and individual reminders."""
from __future__ import annotations

import logging
import tkinter as tk
from datetime import date, datetime
from tkinter import messagebox, ttk
from typing import Callable, Sequence

from config import DEFAULT_DAY_END, DEFAULT_DAY_START, DEFAULT_MIN_GAP_MINUTES, DEFAULT_TASK_COUNT, SNOOZE_MINUTES
from database import Database
from scheduler import BusyPeriod, format_time, parse_time
from theme import COLORS, apply_window_theme


class AvailabilityWindow:
    def __init__(
        self,
        root: tk.Tk,
        database: Database,
        on_save: Callable[[int, int, int, int, Sequence[BusyPeriod]], tuple[int, int]],
    ) -> None:
        self.database = database
        self.on_save = on_save
        self.plan_date = date.today()
        existing = database.get_plan(self.plan_date)
        self.is_replacing_plan = existing is not None

        self.window = tk.Toplevel(root)
        self.window.title("Plan your day — Random Reminder")
        self.window.geometry("570x650")
        self.window.minsize(520, 580)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)

        self.day_start = tk.StringVar(value=format_time(existing["day_start"]) if existing else format_time(DEFAULT_DAY_START))
        self.day_end = tk.StringVar(value=format_time(existing["day_end"]) if existing else format_time(DEFAULT_DAY_END))
        self.task_count = tk.IntVar(value=existing["task_count"] if existing else DEFAULT_TASK_COUNT)
        self.min_gap = tk.IntVar(value=existing["min_gap_minutes"] if existing else DEFAULT_MIN_GAP_MINUTES)
        self.busy_periods: list[BusyPeriod] = database.get_busy_periods(self.plan_date) if existing else []

        self._build()
        self._refresh_busy_list()
        apply_window_theme(self.window)
        self.window.grab_set()
        self.window.focus_force()

    def _build(self) -> None:
        outer = ttk.Frame(self.window, padding=18)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text="What's your day looking like?", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text=(
                "Tell Random Reminder when you're unavailable. It will choose task times in the gaps. "
                "When you change today's plan, completed work stays saved and unfinished reminders are intelligently rescheduled."
            ),
            wraplength=510,
        ).pack(anchor="w", pady=(5, 14))

        day_frame = ttk.LabelFrame(outer, text="Your available day", padding=10)
        day_frame.pack(fill="x", pady=(0, 10))
        row = ttk.Frame(day_frame)
        row.pack(fill="x")
        ttk.Label(row, text="From").pack(side="left")
        ttk.Entry(row, textvariable=self.day_start, width=9).pack(side="left", padx=(7, 18))
        ttk.Label(row, text="Until").pack(side="left")
        ttk.Entry(row, textvariable=self.day_end, width=9).pack(side="left", padx=7)
        ttk.Label(day_frame, text="Use 24-hour time, for example 08:00 and 22:00.", style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

        settings_frame = ttk.LabelFrame(outer, text="Reminder settings", padding=10)
        settings_frame.pack(fill="x", pady=(0, 10))
        settings_row = ttk.Frame(settings_frame)
        settings_row.pack(fill="x")
        ttk.Label(settings_row, text="Tasks today").pack(side="left")
        tk.Spinbox(settings_row, from_=1, to=15, width=5, textvariable=self.task_count).pack(side="left", padx=(7, 22))
        ttk.Label(settings_row, text="Minimum gap (minutes)").pack(side="left")
        tk.Spinbox(settings_row, from_=15, to=240, increment=5, width=6, textvariable=self.min_gap).pack(side="left", padx=7)

        busy_frame = ttk.LabelFrame(outer, text="Busy periods", padding=10)
        busy_frame.pack(fill="both", expand=True, pady=(0, 12))
        ttk.Label(busy_frame, text="Add lectures, work, appointments, meals or anything else you want to avoid.", wraplength=500).pack(anchor="w", pady=(0, 8))

        list_frame = ttk.Frame(busy_frame)
        list_frame.pack(fill="both", expand=True)
        self.busy_list = tk.Listbox(list_frame, height=7, activestyle="dotbox", exportselection=False)
        self.busy_list.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.busy_list.yview)
        scroll.pack(side="right", fill="y")
        self.busy_list.configure(yscrollcommand=scroll.set)

        add_row = ttk.Frame(busy_frame)
        add_row.pack(fill="x", pady=(9, 0))
        self.busy_start = tk.StringVar()
        self.busy_end = tk.StringVar()
        self.busy_label = tk.StringVar(value="Busy")
        ttk.Label(add_row, text="From").grid(row=0, column=0, sticky="w")
        ttk.Entry(add_row, textvariable=self.busy_start, width=8).grid(row=1, column=0, padx=(0, 8), sticky="w")
        ttk.Label(add_row, text="Until").grid(row=0, column=1, sticky="w")
        ttk.Entry(add_row, textvariable=self.busy_end, width=8).grid(row=1, column=1, padx=(0, 8), sticky="w")
        ttk.Label(add_row, text="Label (optional)").grid(row=0, column=2, sticky="w")
        ttk.Entry(add_row, textvariable=self.busy_label, width=18).grid(row=1, column=2, padx=(0, 8), sticky="w")
        ttk.Button(add_row, text="Add period", command=self._add_busy_period).grid(row=1, column=3, sticky="e")
        ttk.Button(busy_frame, text="Remove selected period", command=self._remove_busy_period).pack(anchor="w", pady=(8, 0))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=self.window.destroy).pack(side="right")
        action_text = "Reschedule remaining tasks" if self.is_replacing_plan else "Generate today's schedule"
        ttk.Button(buttons, text=action_text, style="Accent.TButton", command=self._save).pack(side="right", padx=(0, 8))

    def _refresh_busy_list(self) -> None:
        self.busy_list.delete(0, tk.END)
        for period in sorted(self.busy_periods, key=lambda item: item.start_minute):
            label = period.label or "Busy"
            self.busy_list.insert(tk.END, f"{format_time(period.start_minute)}–{format_time(period.end_minute)}   {label}")

    def _add_busy_period(self) -> None:
        try:
            start = parse_time(self.busy_start.get())
            end = parse_time(self.busy_end.get())
            day_start = parse_time(self.day_start.get())
            day_end = parse_time(self.day_end.get())
            if start >= end:
                raise ValueError("A busy period must end after it starts.")
            if start < day_start or end > day_end:
                raise ValueError("Busy periods must fall inside your available day.")
        except ValueError as exc:
            messagebox.showerror("Check the times", str(exc), parent=self.window)
            return

        label = self.busy_label.get().strip() or "Busy"
        self.busy_periods.append(BusyPeriod(start, end, label[:40]))
        self.busy_periods.sort(key=lambda item: item.start_minute)
        self._refresh_busy_list()
        self.busy_start.set("")
        self.busy_end.set("")
        self.busy_label.set("Busy")

    def _remove_busy_period(self) -> None:
        selection = self.busy_list.curselection()
        if not selection:
            return
        index = selection[0]
        ordered = sorted(self.busy_periods, key=lambda item: item.start_minute)
        del ordered[index]
        self.busy_periods = ordered
        self._refresh_busy_list()

    def _save(self) -> None:
        try:
            day_start = parse_time(self.day_start.get())
            day_end = parse_time(self.day_end.get())
            count = int(self.task_count.get())
            gap = int(self.min_gap.get())
            if day_start >= day_end:
                raise ValueError("Your day must end after it starts.")
            if not 1 <= count <= 15:
                raise ValueError("Choose between 1 and 15 tasks.")
            if not 15 <= gap <= 240:
                raise ValueError("Choose a minimum gap between 15 and 240 minutes.")
            for period in self.busy_periods:
                if period.start_minute < day_start or period.end_minute > day_end:
                    raise ValueError("One or more busy periods are outside your available day. Adjust or remove them.")
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Check your settings", str(exc), parent=self.window)
            return

        if self.is_replacing_plan:
            confirmed = messagebox.askyesno(
                "Reschedule the rest of today?",
                "Unfinished reminders will be replaced using your new availability and task priorities. "
                "Completed tasks, logged results and skipped tasks will be kept. Continue?",
                parent=self.window,
            )
            if not confirmed:
                return

        try:
            actual, requested = self.on_save(day_start, day_end, count, gap, self.busy_periods)
        except Exception as exc:  # Keep the setup window open if saving fails.
            messagebox.showerror("Couldn't create the schedule", str(exc), parent=self.window)
            return

        if actual < requested:
            title = "Fewer tasks could fit" if self.is_replacing_plan else "A smaller schedule was created"
            messagebox.showwarning(
                title,
                f"{actual} of {requested} remaining task(s) could fit into the time left, "
                "while respecting busy periods, task priority, recovery rules and the minimum gap.",
                parent=self.window,
            )
        elif self.is_replacing_plan:
            messagebox.showinfo(
                "Remaining day rescheduled",
                f"Your remaining {actual} reminder(s) have been rescheduled. "
                "Completed work and logged results were preserved.",
                parent=self.window,
            )
        else:
            messagebox.showinfo(
                "Today's schedule is ready",
                f"Your {actual} reminders have been scheduled. They'll appear at random times during your available periods.",
                parent=self.window,
            )
        self.window.destroy()



class DailyReminderEditor:
    """Dialog for adding or editing an individual reminder."""

    CUSTOM_TASK = "Custom reminder"

    def __init__(
        self,
        parent: tk.Toplevel,
        database: Database,
        on_saved: Callable[[], None],
        reminder: dict | None = None,
    ) -> None:
        self.database = database
        self.on_saved = on_saved
        self.reminder = reminder
        self.is_editing = reminder is not None
        self.today = date.today()

        self.tasks = database.get_enabled_tasks()
        self.tasks_by_label = {
            f"{task.name} ({task.category})": task
            for task in self.tasks
        }

        self.window = tk.Toplevel(parent)
        self.window.title(
            "Edit reminder" if self.is_editing else "Add reminder"
        )
        self.window.geometry("860x650")
        self.window.minsize(780, 600)
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)

        self.task_choice = tk.StringVar(value=self.CUSTOM_TASK)
        self.name = tk.StringVar()
        self.category = tk.StringVar()
        self.duration = tk.StringVar(value="5")
        self.tracking_unit = tk.StringVar()
        self.recovery_group = tk.StringVar()
        self.recovery_hours = tk.StringVar(value="0")
        self.time_mode = tk.StringVar()
        self.specific_time = tk.StringVar()
        self.save_as_task = tk.BooleanVar(value=False)

        self._build()

        if reminder is not None:
            self._populate_from_reminder(reminder)

        self._update_time_controls()
        apply_window_theme(self.window)
        self.window.grab_set()
        self.window.focus_force()

    def _build(self) -> None:
        outer = ttk.Frame(self.window, padding=18)
        outer.pack(fill="both", expand=True)

        heading = (
            "Edit today's reminder"
            if self.is_editing
            else "Add to today's reminders"
        )

        ttk.Label(
            outer,
            text=heading,
            style="Title.TLabel",
        ).pack(anchor="w")

        ttk.Label(
            outer,
            text=(
                "Choose an existing task or create a one-off reminder. "
                "Your existing schedule and recovery rules will still be respected."
            ),
            wraplength=810,
        ).pack(anchor="w", pady=(5, 14))

        # Main content: two side-by-side columns.
        content = ttk.Frame(outer)
        content.pack(fill="both", expand=True)

        content.columnconfigure(0, weight=3)
        content.columnconfigure(1, weight=2)
        content.rowconfigure(0, weight=1)

        # ---------------------------------------------------------
        # LEFT COLUMN: Reminder details
        # ---------------------------------------------------------

        task_frame = ttk.LabelFrame(
            content,
            text="Reminder details",
            padding=12,
        )
        task_frame.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=(0, 8),
        )

        ttk.Label(task_frame, text="Choose a task").pack(anchor="w")

        choices = [self.CUSTOM_TASK, *self.tasks_by_label.keys()]

        self.task_box = ttk.Combobox(
            task_frame,
            textvariable=self.task_choice,
            values=choices,
            state="readonly",
        )
        self.task_box.pack(fill="x", pady=(3, 12))
        self.task_box.bind(
            "<<ComboboxSelected>>",
            self._task_selected,
        )

        ttk.Label(task_frame, text="Name").pack(anchor="w")

        ttk.Entry(
            task_frame,
            textvariable=self.name,
        ).pack(fill="x", pady=(3, 12))

        ttk.Label(task_frame, text="Description").pack(anchor="w")

        self.description = tk.Text(
            task_frame,
            height=6,
            wrap="word",
            font=("Segoe UI", 9),
        )
        self.description.pack(fill="both", expand=True, pady=(3, 12))

        details = ttk.Frame(task_frame)
        details.pack(fill="x")

        details.columnconfigure(0, weight=2)
        details.columnconfigure(1, weight=1)

        ttk.Label(details, text="Category").grid(
            row=0,
            column=0,
            sticky="w",
        )

        ttk.Label(details, text="Duration (minutes)").grid(
            row=0,
            column=1,
            sticky="w",
            padx=(12, 0),
        )

        ttk.Entry(
            details,
            textvariable=self.category,
        ).grid(
            row=1,
            column=0,
            sticky="ew",
            pady=(3, 0),
        )

        ttk.Entry(
            details,
            textvariable=self.duration,
            width=10,
        ).grid(
            row=1,
            column=1,
            sticky="ew",
            padx=(12, 0),
            pady=(3, 0),
        )

        # ---------------------------------------------------------
        # RIGHT COLUMN: Scheduling and optional settings
        # ---------------------------------------------------------

        right_column = ttk.Frame(content)
        right_column.grid(
            row=0,
            column=1,
            sticky="nsew",
            padx=(8, 0),
        )

        right_column.columnconfigure(0, weight=1)

        recovery_frame = ttk.LabelFrame(
            right_column,
            text="Optional tracking and recovery",
            padding=10,
        )
        recovery_frame.pack(fill="x", pady=(0, 12))

        ttk.Label(
            recovery_frame,
            text="Tracking unit",
        ).pack(anchor="w")

        ttk.Entry(
            recovery_frame,
            textvariable=self.tracking_unit,
        ).pack(fill="x", pady=(3, 8))

        ttk.Label(
            recovery_frame,
            text="Recovery group",
        ).pack(anchor="w")

        ttk.Entry(
            recovery_frame,
            textvariable=self.recovery_group,
        ).pack(fill="x", pady=(3, 8))

        ttk.Label(
            recovery_frame,
            text="Recovery hours",
        ).pack(anchor="w")

        ttk.Entry(
            recovery_frame,
            textvariable=self.recovery_hours,
        ).pack(fill="x", pady=(3, 0))

        time_frame = ttk.LabelFrame(
            right_column,
            text="When should it happen?",
            padding=10,
        )
        time_frame.pack(fill="x")

        if self.is_editing:
            time_options = [
                "Keep current time",
                "Choose a specific time",
            ]
            default_time_mode = "Keep current time"
        else:
            time_options = [
                "Choose a random suitable time",
                "Choose a specific time",
            ]
            default_time_mode = "Choose a random suitable time"

        self.time_mode.set(default_time_mode)

        for option in time_options:
            ttk.Radiobutton(
                time_frame,
                text=option,
                variable=self.time_mode,
                value=option,
                command=self._update_time_controls,
            ).pack(anchor="w", pady=3)

        ttk.Label(
            time_frame,
            text="Time (24-hour HH:MM)",
        ).pack(anchor="w", pady=(10, 3))

        self.time_entry = ttk.Entry(
            time_frame,
            textvariable=self.specific_time,
            width=12,
        )
        self.time_entry.pack(anchor="w")

        # ---------------------------------------------------------
        # BOTTOM: Save options and buttons
        # ---------------------------------------------------------

        if not self.is_editing:
            ttk.Checkbutton(
                outer,
                text="Also save this custom reminder to Manage Tasks",
                variable=self.save_as_task,
            ).pack(anchor="w", pady=(12, 0))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", side="bottom", pady=(12, 0))

        ttk.Button(
            buttons,
            text="Cancel",
            command=self.window.destroy,
        ).pack(side="right")

        ttk.Button(
            buttons,
            text="Save reminder",
            style="Accent.TButton",
            command=self._save,
        ).pack(side="right", padx=(0, 8))

    def _populate_from_reminder(self, reminder: dict) -> None:
        """Fill the dialog with the reminder's existing values."""
        self.name.set(reminder["name"])
        self.category.set(reminder["category"])
        self.duration.set(str(reminder["duration_minutes"]))
        self.tracking_unit.set(reminder.get("tracking_unit", ""))
        self.recovery_group.set(reminder.get("recovery_group", ""))
        self.recovery_hours.set(
            str(reminder.get("recovery_hours") or 0)
        )

        self.description.insert(
            "1.0",
            reminder.get("description", ""),
        )

        template_id = reminder.get("template_id")

        matching_label = next(
            (
                label
                for label, task in self.tasks_by_label.items()
                if task.id == template_id
            ),
            None,
        )

        if matching_label:
            self.task_choice.set(matching_label)
        else:
            self.task_choice.set(self.CUSTOM_TASK)

        scheduled = datetime.fromisoformat(reminder["scheduled_at"])
        self.specific_time.set(scheduled.strftime("%H:%M"))

    def _task_selected(self, _event=None) -> None:
        """Populate the fields when an existing task is selected."""
        task = self.tasks_by_label.get(self.task_choice.get())

        if task is None:
            return

        self.name.set(task.name)
        self.category.set(task.category)
        self.duration.set(str(task.duration_minutes))
        self.tracking_unit.set(task.tracking_unit)
        self.recovery_group.set(task.recovery_group)
        self.recovery_hours.set(str(task.recovery_hours))

        self.description.delete("1.0", tk.END)
        self.description.insert("1.0", task.description)

    def _update_time_controls(self) -> None:
        specific = self.time_mode.get() == "Choose a specific time"

        self.time_entry.configure(
            state="normal" if specific else "disabled"
        )

    def _save(self) -> None:
        selected_task = self.tasks_by_label.get(
            self.task_choice.get()
        )

        scheduled_at = None

        if self.time_mode.get() == "Choose a specific time":
            try:
                minute = parse_time(self.specific_time.get())
                scheduled_at = datetime.combine(
                    self.today,
                    datetime.min.time(),
                ).replace(
                    hour=minute // 60,
                    minute=minute % 60,
                )
            except ValueError as exc:
                messagebox.showerror(
                    "Check the time",
                    str(exc),
                    parent=self.window,
                )
                return

        try:
            duration = int(self.duration.get())
            recovery_hours = float(self.recovery_hours.get())

            if selected_task is not None:
                fields = {
                    "task_template_id": int(selected_task.id),
                }
            else:
                fields = {
                    "name": self.name.get(),
                    "description": self.description.get("1.0", "end-1c"),
                    "category": self.category.get(),
                    "duration_minutes": duration,
                    "tracking_unit": self.tracking_unit.get(),
                    "recovery_group": self.recovery_group.get(),
                    "recovery_hours": recovery_hours,
                }

            if self.is_editing:
                self.database.edit_daily_reminder(
                    int(self.reminder["id"]),
                    **fields,
                    scheduled_at=scheduled_at,
                )
            else:
                self.database.add_daily_reminder(
                    self.today,
                    **fields,
                    save_as_task=(
                        self.save_as_task.get()
                        and selected_task is None
                    ),
                    scheduled_at=scheduled_at,
                )

        except (ValueError, KeyError, TypeError) as exc:
            messagebox.showerror(
                "Couldn't save reminder",
                str(exc),
                parent=self.window,
            )
            return

        except Exception as exc:
            messagebox.showerror(
                "Couldn't save reminder",
                f"An unexpected error occurred:\n\n{exc}",
                parent=self.window,
            )
            return

        self.window.destroy()
        self.on_saved()



class DashboardWindow:
    def __init__(
        self,
        root: tk.Tk,
        database: Database,
        on_action: Callable[[int, str], None],
        on_plan: Callable[[], None],
        on_progress: Callable[[], None],
    ) -> None:
        self.database = database
        self.on_action = on_action
        self.on_plan = on_plan
        self.on_progress = on_progress

        self.window = tk.Toplevel(root)
        self.window.title("Random Reminder")
        self.window.geometry("1050x700")
        self.window.minsize(950, 650)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)

        outer = ttk.Frame(self.window, padding=16)
        outer.pack(fill="both", expand=True)

        top = ttk.Frame(outer)
        top.pack(fill="x")

        title_area = ttk.Frame(top)
        title_area.pack(side="left", fill="x", expand=True)

        ttk.Label(
            title_area,
            text="Today's reminders",
            style="Title.TLabel",
        ).pack(anchor="w")

        self.summary = ttk.Label(title_area, text="")
        self.summary.pack(anchor="w", pady=(3, 0))

        ttk.Button(
            top,
            text="Update availability",
            style="Accent.TButton",
            command=self.on_plan,
        ).pack(side="right", padx=(8, 0))

        ttk.Button(
            top,
            text="Progress & history",
            command=self.on_progress,
        ).pack(side="right", padx=(8, 0))

        ttk.Button(
            top,
            text="Refresh",
            command=self.refresh,
        ).pack(side="right")

        table_frame = ttk.Frame(outer)
        table_frame.pack(fill="both", expand=True, pady=14)

        columns = ("time", "task", "category", "status")

        self.table = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            selectmode="browse",
        )

        self.table.heading("time", text="Time")
        self.table.heading("task", text="Task")
        self.table.heading("category", text="Category")
        self.table.heading("status", text="Status")

        self.table.column("time", width=75, anchor="center")
        self.table.column("task", width=280)
        self.table.column("category", width=130)
        self.table.column("status", width=120, anchor="center")

        self.table.pack(side="left", fill="both", expand=True)

        scroll = ttk.Scrollbar(
            table_frame,
            orient="vertical",
            command=self.table.yview,
        )
        scroll.pack(side="right", fill="y")

        self.table.configure(yscrollcommand=scroll.set)

        self.table.bind(
            "<<TreeviewSelect>>",
            lambda _event: self._update_skip_button(),
        )

        self.table.bind(
            "<Double-1>",
            lambda _event: self._action("complete"),
        )

        # Reminder management buttons.
        management = ttk.Frame(outer)
        management.pack(fill="x", pady=(0, 8))

        ttk.Button(
            management,
            text="Add reminder +",
            style="Accent.TButton",
            command=self._add_reminder,
        ).pack(side="left")

        ttk.Button(
            management,
            text="Edit selected",
            command=self._edit_selected,
        ).pack(side="left", padx=(8, 0))

        # Existing reminder actions.
        actions = ttk.Frame(outer)
        actions.pack(fill="x")

        ttk.Button(
            actions,
            text="Complete",
            style="Accent.TButton",
            command=lambda: self._action("complete"),
        ).pack(side="left")

        ttk.Button(
            actions,
            text=f"Snooze {SNOOZE_MINUTES} min",
            command=lambda: self._action("snooze"),
        ).pack(side="left", padx=8)

        self.skip_button = ttk.Button(
            actions,
            text="Skip",
            command=lambda: self._action("skip"),
        )
        self.skip_button.pack(side="left")

        ttk.Button(
            actions,
            text="Move earlier ↑",
            command=lambda: self._move_selected(-1),
        ).pack(side="left", padx=(18, 4))

        ttk.Button(
            actions,
            text="Move later ↓",
            command=lambda: self._move_selected(1),
        ).pack(side="left")

        ttk.Label(
            actions,
            text="Closing this window keeps the app running in the system tray.",
            style="Muted.TLabel",
        ).pack(side="right")

        apply_window_theme(self.window)
        self.refresh()
        self.window.lift()

    def refresh(self) -> None:
        selection = self.table.selection()
        selected_id = selection[0] if selection else None
        
        today = date.today()
        plan = self.database.get_plan(today)

        reminders = [
            item
            for item in self.database.get_reminders(today)
            if item["status"] != "rescheduled"
        ]

        counts = self.database.get_daily_counts(today)

        for item in self.table.get_children():
            self.table.delete(item)

        status_names = {
            "pending": "Scheduled",
            "notified": "Due now",
            "completed": "Completed",
            "skipped": "Skipped",
            "missed": "Missed",
            "rescheduled": "Replaced",
        }

        for reminder in reminders:

            if selected_id is not None and self.table.exists(selected_id):
                self.table.selection_set(selected_id)
                self.table.focus(selected_id)

            scheduled = datetime.fromisoformat(
                reminder["scheduled_at"]
            )

            self.table.insert(
                "",
                "end",
                iid=str(reminder["id"]),
                values=(
                    scheduled.strftime("%H:%M"),
                    reminder["name"],
                    reminder["category"].title(),
                    status_names.get(
                        reminder["status"],
                        reminder["status"],
                    ),
                ),
            )

        if plan:
            window_text = (
                f"Available {format_time(plan['day_start'])}"
                f"–{format_time(plan['day_end'])}"
            )
        else:
            window_text = "No schedule has been created for today yet."

        self.summary.configure(
            text=(
                f"{window_text}   •   "
                f"{counts['completed']}/{counts['total']} completed   •   "
                f"{counts['skipped']} skipped"
            )
        )
        self._update_skip_button()

    def _selected_reminder(self) -> dict | None:
        selection = self.table.selection()

        if not selection:
            messagebox.showinfo(
                "Select a reminder",
                "Select a reminder from today's list first.",
                parent=self.window,
            )
            return None

        reminder_id = int(selection[0])
        reminder = self.database.get_reminder(reminder_id)

        if reminder is None:
            messagebox.showwarning(
                "Reminder not found",
                "That reminder no longer exists. Refresh the dashboard.",
                parent=self.window,
            )
            self.refresh()
            return None

        return reminder


    def _update_skip_button(self) -> None:
        """Set the button according to the selected reminder's database status."""
        selection = self.table.selection()

        if not selection:
            self.skip_button.configure(
                text="Skip",
                command=lambda: self._action("skip"),
            )
            return

        reminder = self.database.get_reminder(int(selection[0]))

        if reminder is None:
            self.skip_button.configure(
                text="Skip",
                command=lambda: self._action("skip"),
            )
            return

        status = reminder["status"]

        if status == "skipped":
            self.skip_button.configure(
                text="Unskip",
                command=self._unskip_selected,
            )
        else:
            self.skip_button.configure(
                text="Skip",
                command=lambda: self._action("skip"),
            )

    def _add_reminder(self) -> None:
        if self.database.get_plan(date.today()) is None:
            messagebox.showwarning(
                "No daily schedule",
                "Create today's schedule before adding individual reminders.",
                parent=self.window,
            )
            return

        DailyReminderEditor(
            self.window,
            self.database,
            on_saved=self.refresh,
        )

    def _edit_selected(self) -> None:
        reminder = self._selected_reminder()

        if reminder is None:
            return

        if reminder["status"] not in {"pending", "notified", "skipped"}:
            messagebox.showinfo(
                "Cannot edit reminder",
                "Only scheduled, due or skipped reminders can be edited.",
                parent=self.window,
            )
            return

        DailyReminderEditor(
            self.window,
            self.database,
            on_saved=self.refresh,
            reminder=reminder,
        )

    def _unskip_selected(self) -> None:
        reminder = self._selected_reminder()

        if reminder is None:
            return

        if reminder["status"] != "skipped":
            messagebox.showinfo(
                "Reminder isn't skipped",
                "Select a reminder whose status is Skipped.",
                parent=self.window,
            )
            return

        try:
            restored_at = self.database.restore_skipped_reminder(
                int(reminder["id"])
            )
        except (ValueError, KeyError) as exc:
            messagebox.showwarning(
                "Couldn't restore reminder",
                str(exc),
                parent=self.window,
            )
            return

        self.refresh()

        item_id = str(reminder["id"])

        if self.table.exists(item_id):
            self.table.selection_set(item_id)
            self.table.focus(item_id)
            self.table.see(item_id)

        messagebox.showinfo(
            "Reminder restored",
            f"{reminder['name']} has been restored for "
            f"{restored_at.strftime('%H:%M')}.",
            parent=self.window,
        )

    def _move_selected(self, direction: int) -> None:
        selection = self.table.selection()

        if not selection:
            messagebox.showinfo(
                "Select a reminder",
                "Select an upcoming reminder first.",
                parent=self.window,
            )
            return

        reminder_id = int(selection[0])

        try:
            moved = self.database.move_daily_reminder(
                reminder_id,
                direction,
            )
        except (ValueError, KeyError) as exc:
            messagebox.showwarning(
                "Couldn't move reminder",
                str(exc),
                parent=self.window,
            )
            return

        if not moved:
            messagebox.showinfo(
                "Can't move further",
                "That reminder is already at the edge of the upcoming schedule.",
                parent=self.window,
            )
            return

        self.refresh()

        item_id = str(reminder_id)

        if self.table.exists(item_id):
            self.table.selection_set(item_id)
            self.table.focus(item_id)
            self.table.see(item_id)

    def _action(self, action: str) -> None:
        selection = self.table.selection()

        if not selection:
            messagebox.showinfo(
                "Select a reminder",
                "Select a reminder first.",
                parent=self.window,
            )
            return

        reminder_id = int(selection[0])
        self.on_action(reminder_id, action)
        self.refresh()


class TaskManagerWindow:
    """Create, edit, enable, disable and delete task templates."""

    def __init__(self, root: tk.Tk, database: Database) -> None:
        self.database = database
        self.tasks_by_id: dict[int, dict] = {}
        self.window = tk.Toplevel(root)
        self.window.title("Manage tasks — Random Reminder")
        self.window.geometry("1080x590")
        self.window.minsize(900, 500)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)

        outer = ttk.Frame(self.window, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Manage your tasks", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text=(
                "Every activity is listed below, including disabled tasks. Move tasks up or down to set importance: "
                "the top of the list is most important and gets favoured when reminders are selected or rescheduled."
            ),
            wraplength=800,
        ).pack(anchor="w", pady=(4, 12))

        table_frame = ttk.Frame(outer)
        table_frame.pack(fill="both", expand=True)
        columns = ("priority", "name", "category", "duration", "metric", "weight", "recovery_group", "recovery", "enabled")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        headings = {
            "priority": "Order",
            "name": "Task",
            "category": "Category",
            "duration": "Duration",
            "metric": "Record on completion",
            "weight": "Selection weight",
            "recovery_group": "Recovery group",
            "recovery": "Rest period",
            "enabled": "Status",
        }
        widths = {"priority": 55, "name": 190, "category": 110, "duration": 80, "metric": 120,
                  "weight": 100, "recovery_group": 140, "recovery": 90, "enabled": 80}
        for column in columns:
            self.table.heading(column, text=headings[column])
            self.table.column(column, width=widths[column], anchor="w" if column in {"name", "category"} else "center")
        self.table.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.bind(
            "<<TreeviewSelect>>",
            lambda _event: self._update_skip_button(),
        )
        self.table.bind("<Double-1>", lambda _event: self._edit_selected())
        self.table.bind("<<TreeviewSelect>>", lambda _event: self._update_selection_buttons())

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill="x", pady=(12, 0))
        ttk.Button(toolbar, text="Add task", style="Accent.TButton", command=self._add_task).pack(side="left")
        ttk.Button(toolbar, text="Edit", command=self._edit_selected).pack(side="left", padx=(7, 0))
        self.toggle_button = ttk.Button(toolbar, text="Disable", command=self._toggle_selected)
        self.toggle_button.pack(side="left", padx=(7, 0))
        self.move_up_button = ttk.Button(toolbar, text="Move up ↑", command=lambda: self._move_selected(-1))
        self.move_up_button.pack(side="left", padx=(18, 0))
        self.move_down_button = ttk.Button(toolbar, text="Move down ↓", command=lambda: self._move_selected(1))
        self.move_down_button.pack(side="left", padx=(7, 0))
        ttk.Button(toolbar, text="Delete", command=self._delete_selected).pack(side="left", padx=(7, 0))
        ttk.Button(toolbar, text="Close", command=self.window.destroy).pack(side="right")

        ttk.Label(
            outer,
            text=(
                "Use Move up / Move down to reorder importance. New plans favour higher-ranked tasks; "
                "changing today's availability will reschedule unfinished reminders and preserve completed work."
            ),
            style="Muted.TLabel",
            wraplength=800,
        ).pack(anchor="w", pady=(10, 0))

        apply_window_theme(self.window)
        self.refresh()
        self.window.lift()

    def refresh(self) -> None:
        for item in self.table.get_children():
            self.table.delete(item)
        self.tasks_by_id.clear()
        for position, task in enumerate(self.database.get_all_tasks(), start=1):
            task_id = int(task["id"])
            self.tasks_by_id[task_id] = task
            self.table.insert(
                "",
                "end",
                iid=str(task_id),
                values=(
                    f"#{position}",
                    task["name"],
                    task["category"].title(),
                    f"{task['duration_minutes']} min",
                    task.get("tracking_unit") or "—",
                    f"{task['weight']:.1f}",
                    task.get("recovery_group") or "—",
                    f"{task.get('recovery_hours', 0):g} h" if task.get("recovery_hours", 0) else "None",
                    "Enabled" if task["enabled"] else "Disabled",
                ),
            )
        self._update_selection_buttons()

    def _selected_task(self) -> dict | None:
        selection = self.table.selection()
        if not selection:
            return None
        return self.tasks_by_id.get(int(selection[0]))

    def _update_selection_buttons(self) -> None:
        task = self._selected_task()
        if task is None:
            self.toggle_button.configure(text="Enable / disable", state="disabled")
            self.move_up_button.configure(state="disabled")
            self.move_down_button.configure(state="disabled")
            return

        self.toggle_button.configure(
            text="Disable" if task["enabled"] else "Enable",
            state="normal",
        )
        ordered_ids = [int(item["id"]) for item in self.database.get_all_tasks()]
        index = ordered_ids.index(int(task["id"]))
        self.move_up_button.configure(state="normal" if index > 0 else "disabled")
        self.move_down_button.configure(state="normal" if index < len(ordered_ids) - 1 else "disabled")

    def _move_selected(self, direction: int) -> None:
        task = self._selected_task()
        if task is None:
            return
        try:
            moved = self.database.move_task_priority(int(task["id"]), direction)
        except (ValueError, KeyError) as exc:
            messagebox.showerror("Couldn't reorder task", str(exc), parent=self.window)
            return
        if moved:
            task_id = str(task["id"])
            self.refresh()
            if self.table.exists(task_id):
                self.table.selection_set(task_id)
                self.table.focus(task_id)
                self.table.see(task_id)

    def _add_task(self) -> None:
        self._open_editor(None)

    def _edit_selected(self) -> None:
        task = self._selected_task()
        if task is None:
            messagebox.showinfo("Select a task", "Select a task to edit first.", parent=self.window)
            return
        self._open_editor(task)

    def _open_editor(self, task: dict | None) -> None:
        dialog = tk.Toplevel(self.window)
        dialog.title("Add task" if task is None else "Edit task")
        dialog.geometry("560x640")
        dialog.minsize(500, 600)
        dialog.transient(self.window)
        dialog.grab_set()

        name_var = tk.StringVar(value=task["name"] if task else "")
        category_var = tk.StringVar(value=task["category"] if task else "Exercise")
        duration_var = tk.StringVar(value=str(task["duration_minutes"] if task else 5))
        weight_var = tk.StringVar(value=f"{task['weight']:.1f}" if task else "1.0")
        tracking_unit_var = tk.StringVar(value=task.get("tracking_unit", "") if task else "")
        recovery_group_var = tk.StringVar(value=task.get("recovery_group", "") if task else "")
        recovery_hours_var = tk.StringVar(value=f"{task.get('recovery_hours', 0):g}" if task else "0")

        outer = ttk.Frame(dialog, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Task name").pack(anchor="w")
        name_entry = ttk.Entry(outer, textvariable=name_var)
        name_entry.pack(fill="x", pady=(3, 10))

        ttk.Label(outer, text="Description").pack(anchor="w")
        description = tk.Text(outer, height=5, wrap="word")
        description.pack(fill="x", pady=(3, 10))
        if task:
            description.insert("1.0", task["description"])

        ttk.Label(outer, text="Category").pack(anchor="w")
        categories = sorted({item["category"] for item in self.tasks_by_id.values()}, key=str.casefold)
        category_box = ttk.Combobox(outer, textvariable=category_var, values=categories)
        category_box.pack(fill="x", pady=(3, 10))

        settings = ttk.Frame(outer)
        settings.pack(fill="x")
        duration_frame = ttk.Frame(settings)
        duration_frame.pack(side="left", fill="x", expand=True)
        ttk.Label(duration_frame, text="Duration (minutes)").pack(anchor="w")
        tk.Spinbox(duration_frame, from_=1, to=180, textvariable=duration_var, width=8).pack(anchor="w", pady=(3, 0))
        weight_frame = ttk.Frame(settings)
        weight_frame.pack(side="left", fill="x", expand=True, padx=(18, 0))
        ttk.Label(weight_frame, text="Selection weight (0.1–5.0)").pack(anchor="w")
        tk.Spinbox(
            weight_frame,
            from_=0.1,
            to=5.0,
            increment=0.1,
            format="%.1f",
            textvariable=weight_var,
            width=8,
        ).pack(anchor="w", pady=(3, 0))

        ttk.Label(outer, text="Result to record when completed (optional)").pack(anchor="w", pady=(14, 0))
        tracking_entry = ttk.Entry(outer, textvariable=tracking_unit_var)
        tracking_entry.pack(fill="x", pady=(3, 0))
        ttk.Label(
            outer,
            text="Examples: reps, seconds, minutes, pages or glasses. Leave blank for no result prompt.",
            style="Muted.TLabel",
            wraplength=450,
        ).pack(anchor="w", pady=(3, 0))

        ttk.Label(outer, text="Recovery group (optional)").pack(anchor="w", pady=(14, 0))
        recovery_group_entry = ttk.Entry(outer, textvariable=recovery_group_var)
        recovery_group_entry.pack(fill="x", pady=(3, 0))
        ttk.Label(
            outer,
            text="Activities in the same group avoid overlapping recovery periods. Examples: upper body, lower body, core.",
            style="Muted.TLabel",
            wraplength=500,
        ).pack(anchor="w", pady=(3, 0))
        recovery_row = ttk.Frame(outer)
        recovery_row.pack(fill="x", pady=(8, 0))
        ttk.Label(recovery_row, text="Recovery period (hours)").pack(side="left")
        tk.Spinbox(
            recovery_row, from_=0, to=168, increment=1, textvariable=recovery_hours_var, width=8
        ).pack(side="left", padx=(10, 0))
        ttk.Label(
            outer,
            text="Set to 0 for no recovery restriction. A task is held back until this period has passed after another completed task in the same group.",
            style="Muted.TLabel",
            wraplength=500,
        ).pack(anchor="w", pady=(3, 0))

        ttk.Label(
            outer,
            text="A weight of 2.0 makes a task about twice as likely to be chosen as a task weighted 1.0.",
            style="Muted.TLabel",
            wraplength=450,
        ).pack(anchor="w", pady=(12, 0))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", side="bottom", pady=(16, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")

        def save() -> None:
            try:
                duration = int(duration_var.get())
                weight = float(weight_var.get())
                recovery_hours = float(recovery_hours_var.get())
                values = (
                    name_var.get(),
                    description.get("1.0", "end-1c"),
                    category_var.get(),
                    duration,
                    weight,
                    tracking_unit_var.get(),
                    recovery_group_var.get(),
                    recovery_hours,
                )
                if task is None:
                    self.database.add_task(*values)
                else:
                    self.database.update_task(int(task["id"]), *values)
            except (ValueError, tk.TclError) as exc:
                messagebox.showerror("Check the task details", str(exc), parent=dialog)
                return
            except KeyError as exc:
                messagebox.showerror("Task no longer exists", str(exc), parent=dialog)
                dialog.destroy()
                self.refresh()
                return
            dialog.destroy()
            self.refresh()

        ttk.Button(buttons, text="Save task", style="Accent.TButton", command=save).pack(side="right", padx=(0, 8))
        apply_window_theme(dialog)
        name_entry.focus_set()

    def _toggle_selected(self) -> None:
        task = self._selected_task()
        if task is None:
            return
        try:
            self.database.set_task_enabled(int(task["id"]), not bool(task["enabled"]))
        except (ValueError, KeyError) as exc:
            messagebox.showerror("Couldn't change task", str(exc), parent=self.window)
        self.refresh()
        task_id = str(task["id"])
        if self.table.exists(task_id):
            self.table.selection_set(task_id)

    def _delete_selected(self) -> None:
        task = self._selected_task()
        if task is None:
            messagebox.showinfo("Select a task", "Select a task to delete first.", parent=self.window)
            return
        confirmed = messagebox.askyesno(
            "Delete task?",
            f"Delete '{task['name']}'? Existing reminders that already use this task will be kept.",
            parent=self.window,
        )
        if not confirmed:
            return
        try:
            self.database.delete_task(int(task["id"]))
        except (ValueError, KeyError) as exc:
            messagebox.showerror("Couldn't delete task", str(exc), parent=self.window)
        self.refresh()


class ReminderWindow:
    def __init__(
        self,
        root: tk.Tk,
        reminder: dict,
        on_action: Callable[[int, str], None],
        on_close: Callable[[int], None],
    ) -> None:
        self.reminder = reminder
        self.on_action = on_action
        self.on_close = on_close
        self._closed = False
        self.window = tk.Toplevel(root)
        self.window.title("A task is ready")
        self.window.geometry("430x300")
        self.window.resizable(False, False)
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        outer = ttk.Frame(self.window, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Time for a quick challenge", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text=reminder["name"], font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(12, 4))
        ttk.Label(outer, text=reminder["description"], wraplength=350, justify="left").pack(anchor="w")
        ttk.Label(outer, text=f"Category: {reminder['category'].title()}  •  About {reminder['duration_minutes']} min", style="Muted.TLabel").pack(anchor="w", pady=(8, 12))
        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", side="bottom")
        ttk.Button(buttons, text="Skip", command=lambda: self._choose("skip")).pack(side="left")
        ttk.Button(buttons, text=f"Snooze {SNOOZE_MINUTES} min", command=lambda: self._choose("snooze")).pack(side="right")
        ttk.Button(buttons, text="Complete", style="Accent.TButton", command=lambda: self._choose("complete")).pack(side="right", padx=8)
        apply_window_theme(self.window)
        self.window.lift()

    def _choose(self, action: str) -> None:
        self.on_action(int(self.reminder["id"]), action)
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.window.destroy()
        except tk.TclError:
            pass
        self.on_close(int(self.reminder["id"]))

class CompletionEntryWindow:
    """Ask for a numeric result before marking a tracked task complete."""

    def __init__(
        self,
        root: tk.Tk,
        reminder: dict,
        on_save: Callable[[float | None], None],
    ) -> None:
        self.reminder = reminder
        self.on_save = on_save
        self.window = tk.Toplevel()
        logging.info(
            "PARENT WINDOW DEBUG: root state=%s viewable=%s",
            root.state(),
            root.winfo_viewable(),
        )
        self.window.title(f"Log {reminder['name']} — Random Reminder")
        self.window.geometry("430x340")
        self.window.resizable(False, False)
        self.window.grab_set()
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)

        unit = reminder.get("tracking_unit") or "result"
        prompts = {
            "reps": "How many reps did you do?",
            "seconds": "How many seconds did you hold it for?",
            "minutes": "How many minutes did you spend?",
            "pages": "How many pages did you read?",
            "glasses": "How many glasses did you drink?",
        }
        prompt = prompts.get(unit, f"Enter the number of {unit} you completed.")
        self.value = tk.StringVar()

        outer = ttk.Frame(self.window, padding=22)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Nice work!", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text=reminder["name"], font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(10, 3))
        ttk.Label(
            outer,
            text=prompt,
            style="Subtitle.TLabel",
        ).pack(anchor="w", pady=(0, 12))

        entry_row = ttk.Frame(outer)
        entry_row.pack(fill="x")
        entry = ttk.Entry(entry_row, textvariable=self.value, font=("Segoe UI", 15, "bold"))
        entry.pack(side="left", fill="x", expand=True)
        ttk.Label(entry_row, text=unit, style="Muted.TLabel").pack(side="left", padx=(10, 0))
        entry.bind("<Return>", lambda _event: self._save())

        ttk.Label(
            outer,
            text="Enter a number. You can also complete the task without recording a result.",
            style="Muted.TLabel",
            wraplength=380,
        ).pack(anchor="w", pady=(9, 12))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", side="bottom")
        ttk.Button(
            buttons, text="Complete without logging", command=lambda: self._finish(None)
        ).pack(side="left")
        ttk.Button(
            buttons, text="Save & complete", style="Accent.TButton", command=self._save
        ).pack(side="right")

        apply_window_theme(self.window)
        entry.focus_set()
        self.window.lift()

        logging.info(
            "COMPLETION WINDOW DEBUG: state=%s viewable=%s geometry=%s position=(%s,%s) screen=(%s,%s)",
            self.window.state(),
            self.window.winfo_viewable(),
            self.window.winfo_geometry(),
            self.window.winfo_rootx(),
            self.window.winfo_rooty(),
            self.window.winfo_screenwidth(),
            self.window.winfo_screenheight(),
        )

    def _save(self) -> None:
        raw = self.value.get().strip().replace(",", ".")
        try:
            value = float(raw)
            if value < 0 or value != value or value in (float("inf"), float("-inf")):
                raise ValueError
        except ValueError:
            messagebox.showerror("Enter a valid result", "Please enter a non-negative number, such as 8 or 12.5.", parent=self.window)
            return
        self._finish(value)

    def _finish(self, value: float | None) -> None:
        try:
            self.on_save(value)
        except Exception as exc:
            messagebox.showerror("Couldn't save your result", str(exc), parent=self.window)
            return
        try:
            self.window.destroy()
        except tk.TclError:
            pass


class ProgressWindow:
    """Show recorded results, session editing, personal goals and progress charts."""

    GOAL_TYPES = {
        "Best single result": "best",
        "Weekly total": "weekly_total",
        "Sessions per week": "weekly_sessions",
    }

    def __init__(self, root: tk.Tk, database: Database) -> None:
        self.database = database
        self.summaries: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.goals: dict[int, dict] = {}
        self.window = tk.Toplevel(root)
        self.window.title("Progress & history — Random Reminder")
        self.window.geometry("1120x750")
        self.window.minsize(920, 640)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)

        outer = ttk.Frame(self.window, padding=18)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        heading = ttk.Frame(header)
        heading.pack(side="left", fill="x", expand=True)
        ttk.Label(heading, text="Your progress", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            heading,
            text="Review sessions, correct results and set targets for your activities.",
            style="Subtitle.TLabel",
        ).pack(anchor="w", pady=(3, 0))
        ttk.Button(header, text="Refresh", command=self.refresh).pack(side="right")

        ttk.Label(outer, text="Tracked activities", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(16, 7))
        summary_frame = ttk.Frame(outer)
        summary_frame.pack(fill="x")
        summary_columns = ("task", "metric", "sessions", "total", "average", "best", "last")
        self.summary_table = ttk.Treeview(
            summary_frame, columns=summary_columns, show="headings", height=5, selectmode="browse"
        )
        headings = {
            "task": "Activity", "metric": "Metric", "sessions": "Sessions",
            "total": "Total", "average": "Average", "best": "Best", "last": "Last recorded",
        }
        widths = {"task": 190, "metric": 90, "sessions": 75, "total": 100, "average": 100, "best": 90, "last": 150}
        for column in summary_columns:
            self.summary_table.heading(column, text=headings[column])
            self.summary_table.column(column, width=widths[column], anchor="w" if column == "task" else "center")
        self.summary_table.pack(fill="x")
        self.summary_table.bind("<<TreeviewSelect>>", lambda _event: self._show_selected())

        goal_panel = ttk.Frame(outer, padding=10, style="Card.TFrame")
        goal_panel.pack(fill="x", pady=(10, 0))
        goal_header = ttk.Frame(goal_panel, style="Card.TFrame")
        goal_header.pack(fill="x")
        self.goal_info = ttk.Label(
            goal_header, text="Select an activity to view or set a personal goal.", style="Muted.TLabel"
        )
        self.goal_info.pack(side="left", fill="x", expand=True)
        self.goal_add_button = ttk.Button(goal_header, text="Set goal", command=self._set_goal)
        self.goal_add_button.pack(side="right")
        self.goal_remove_button = ttk.Button(goal_header, text="Remove goal", command=self._remove_goal)
        self.goal_remove_button.pack(side="right", padx=(0, 7))
        self.goal_progress = ttk.Progressbar(goal_panel, maximum=100, mode="determinate", style="Blue.Horizontal.TProgressbar")
        self.goal_progress.pack(fill="x", pady=(8, 0))

        lower = ttk.Frame(outer)
        lower.pack(fill="both", expand=True, pady=(14, 0))
        history_panel = ttk.Frame(lower)
        history_panel.pack(side="left", fill="both", expand=True)
        ttk.Label(history_panel, text="Recent sessions", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(0, 7))
        history_columns = ("date", "time", "result", "notes", "source")
        self.history_table = ttk.Treeview(history_panel, columns=history_columns, show="headings", height=9)
        for column, heading_text, width in (
            ("date", "Date", 105), ("time", "Time", 75), ("result", "Result", 115),
            ("notes", "Notes", 150), ("source", "Source", 80)
        ):
            self.history_table.heading(column, text=heading_text)
            self.history_table.column(column, width=width, anchor="w" if column == "notes" else "center")
        self.history_table.pack(fill="both", expand=True)
        self.history_table.bind("<Double-1>", lambda _event: self._edit_session())

        session_actions = ttk.Frame(history_panel)
        session_actions.pack(fill="x", pady=(8, 0))
        ttk.Button(session_actions, text="Add session", style="Accent.TButton", command=self._add_manual_session).pack(side="left")
        ttk.Button(session_actions, text="Edit selected", command=self._edit_session).pack(side="left", padx=(7, 0))
        ttk.Button(session_actions, text="Delete selected", command=self._delete_session).pack(side="left", padx=(7, 0))

        chart_panel = ttk.Frame(lower)
        chart_panel.pack(side="left", fill="both", expand=True, padx=(16, 0))
        self.chart_title = ttk.Label(chart_panel, text="Progress over time", font=("Segoe UI", 12, "bold"))
        self.chart_title.pack(anchor="w", pady=(0, 7))
        self.chart = tk.Canvas(
            chart_panel, height=250, background=COLORS["panel"], highlightthickness=0, relief="flat"
        )
        self.chart.pack(fill="both", expand=True)
        self.chart.bind("<Configure>", lambda _event: self._draw_chart())

        self.empty_label = ttk.Label(
            outer,
            text="No results recorded yet. Complete a tracked task and enter your result to start building your history.",
            style="Muted.TLabel",
            wraplength=1000,
        )
        self.empty_label.pack(anchor="w", pady=(10, 0))

        apply_window_theme(self.window)
        self.refresh()
        self.window.lift()

    @staticmethod
    def _number(value: float | int | None) -> str:
        if value is None:
            return "—"
        number = float(value)
        return str(int(number)) if number.is_integer() else f"{number:.1f}"

    def refresh(self) -> None:
        summaries = self.database.get_tracked_task_summaries()
        previous = self.summary_table.selection()
        previous_key = previous[0] if previous else None
        self.goals = {int(goal["task_template_id"]): goal for goal in self.database.get_task_goals()}
        for item in self.summary_table.get_children():
            self.summary_table.delete(item)
        self.summaries.clear()
        for index, summary in enumerate(summaries):
            item_id = str(index)
            self.summaries[item_id] = summary
            completed = datetime.fromisoformat(summary["last_completed_at"])
            self.summary_table.insert(
                "", "end", iid=item_id,
                values=(
                    summary["name"], summary["tracking_unit"], summary["sessions"],
                    self._number(summary["total_value"]), self._number(summary["average_value"]),
                    self._number(summary["best_value"]), completed.strftime("%d %b %Y"),
                ),
            )
        self.empty_label.configure(
            text=(
                "No results recorded yet. Complete a tracked task and enter your result to start building your history."
                if not summaries else "Select an activity to review its sessions, edit results or set a goal."
            )
        )
        if previous_key and self.summary_table.exists(previous_key):
            self.summary_table.selection_set(previous_key)
            self._show_selected()
        elif summaries:
            first = self.summary_table.get_children()[0]
            self.summary_table.selection_set(first)
            self._show_selected()
        else:
            self._clear_history()

    def _selected_summary(self) -> dict | None:
        selection = self.summary_table.selection()
        return self.summaries.get(selection[0]) if selection else None

    def _clear_history(self) -> None:
        for item in self.history_table.get_children():
            self.history_table.delete(item)
        self.sessions.clear()
        self.chart.delete("all")
        self.chart_title.configure(text="Progress over time")
        self.goal_info.configure(text="Select an activity to view or set a personal goal.")
        self.goal_progress.configure(value=0)
        self.goal_add_button.configure(state="disabled")
        self.goal_remove_button.configure(state="disabled")

    def _show_selected(self) -> None:
        summary = self._selected_summary()
        if not summary:
            self._clear_history()
            return
        history = self.database.get_task_result_history(summary["name"], summary["tracking_unit"], summary.get("task_template_id"))
        for item in self.history_table.get_children():
            self.history_table.delete(item)
        self.sessions.clear()
        for session in history:
            session_id = str(session["session_id"])
            self.sessions[session_id] = session
            completed = datetime.fromisoformat(session["completed_at"])
            note = session.get("notes", "")
            self.history_table.insert(
                "", "end", iid=session_id,
                values=(
                    completed.strftime("%d %b %Y"), completed.strftime("%H:%M"),
                    f"{self._number(session['result_value'])} {session['tracking_unit']}",
                    note[:32] + ("…" if len(note) > 32 else ""),
                    "Manual" if session.get("source") == "manual" else "Reminder",
                ),
            )
        self.chart_title.configure(text=f"{summary['name']} — {summary['tracking_unit']}")
        self._draw_chart(history)
        self._show_goal(summary)

    def _show_goal(self, summary: dict) -> None:
        task_id = summary.get("task_template_id")
        goal = self.goals.get(int(task_id)) if task_id is not None else None
        if task_id is None:
            self.goal_info.configure(text="This task template no longer exists, so a new goal cannot be set.")
            self.goal_progress.configure(value=0)
            self.goal_add_button.configure(state="disabled")
            self.goal_remove_button.configure(state="disabled")
            return
        self.goal_add_button.configure(state="normal")
        if not goal:
            self.goal_info.configure(text=f"No goal set for {summary['name']}. Set a personal target to track progress.")
            self.goal_progress.configure(value=0)
            self.goal_remove_button.configure(state="disabled")
            return
        self.goal_remove_button.configure(state="normal")
        current = self.database.get_task_goal_progress(int(task_id), goal["goal_type"])
        target = float(goal["target_value"])
        percent = min(100.0, current / target * 100.0)
        goal_names = {"best": "Best single result", "weekly_total": "Weekly total", "weekly_sessions": "Sessions this week"}
        unit = "sessions" if goal["goal_type"] == "weekly_sessions" else summary["tracking_unit"]
        self.goal_info.configure(
            text=f"{goal_names[goal['goal_type']]}: {self._number(current)} / {self._number(target)} {unit}  •  {percent:.0f}%"
            + ("  •  Goal reached!" if current >= target else "")
        )
        self.goal_progress.configure(value=percent)

    def _edit_session(self) -> None:
        selection = self.history_table.selection()
        if not selection:
            messagebox.showinfo("Select a session", "Select a session to edit first.", parent=self.window)
            return
        session = self.sessions.get(selection[0])
        if not session:
            return
        self._open_session_editor(session=session)

    def _add_manual_session(self) -> None:
        summary = self._selected_summary()
        if not summary or summary.get("task_template_id") is None:
            messagebox.showinfo("Select an activity", "Select an activity with a saved task template first.", parent=self.window)
            return
        self._open_session_editor(task=summary)

    def _open_session_editor(self, session: dict | None = None, task: dict | None = None) -> None:
        is_edit = session is not None
        dialog = tk.Toplevel(self.window)
        title = "Edit session" if is_edit else f"Add {task['name']} session"
        dialog.title(title)
        dialog.geometry("480x390")
        dialog.minsize(440, 360)
        dialog.transient(self.window)
        dialog.grab_set()

        unit = session["tracking_unit"] if is_edit else task["tracking_unit"]
        value_var = tk.StringVar(value=self._number(session["result_value"]) if is_edit else "")
        date_var = tk.StringVar(value=datetime.fromisoformat(session["completed_at"]).strftime("%Y-%m-%d %H:%M") if is_edit else datetime.now().strftime("%Y-%m-%d %H:%M"))
        outer = ttk.Frame(dialog, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=title, style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text=f"Result ({unit})").pack(anchor="w", pady=(12, 3))
        value_entry = ttk.Entry(outer, textvariable=value_var, font=("Segoe UI", 13, "bold"))
        value_entry.pack(fill="x")
        ttk.Label(outer, text="Date and time (YYYY-MM-DD HH:MM)").pack(anchor="w", pady=(10, 3))
        date_entry = ttk.Entry(outer, textvariable=date_var)
        date_entry.pack(fill="x")
        ttk.Label(outer, text="Notes (optional)").pack(anchor="w", pady=(10, 3))
        notes = tk.Text(outer, height=4, wrap="word")
        notes.pack(fill="both", expand=True)
        if is_edit:
            notes.insert("1.0", session.get("notes", ""))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")

        def save() -> None:
            try:
                value = float(value_var.get().strip().replace(",", "."))
                completed_at = datetime.strptime(date_var.get().strip(), "%Y-%m-%d %H:%M")
                note_text = notes.get("1.0", "end-1c")
                if is_edit:
                    self.database.update_session(int(session["session_id"]), value, note_text, completed_at)
                else:
                    self.database.add_manual_session(int(task["task_template_id"]), value, completed_at, note_text)
            except (ValueError, TypeError) as exc:
                messagebox.showerror("Check the session details", str(exc), parent=dialog)
                return
            except KeyError as exc:
                messagebox.showerror("Session or task not found", str(exc), parent=dialog)
                return
            dialog.destroy()
            self.refresh()

        ttk.Button(buttons, text="Save session", style="Accent.TButton", command=save).pack(side="right", padx=(0, 8))
        apply_window_theme(dialog)
        value_entry.focus_set()

    def _delete_session(self) -> None:
        selection = self.history_table.selection()
        if not selection:
            messagebox.showinfo("Select a session", "Select a session to delete first.", parent=self.window)
            return
        session = self.sessions.get(selection[0])
        if not session:
            return
        if not messagebox.askyesno(
            "Delete session?",
            f"Remove the recorded {session['result_value']:g} {session['tracking_unit']} result for {session['name']}?",
            parent=self.window,
        ):
            return
        self.database.delete_session(int(session["session_id"]))
        self.refresh()

    def _set_goal(self) -> None:
        summary = self._selected_summary()
        if not summary or summary.get("task_template_id") is None:
            return
        task_id = int(summary["task_template_id"])
        existing = self.goals.get(task_id)
        dialog = tk.Toplevel(self.window)
        dialog.title(f"Set goal — {summary['name']}")
        dialog.geometry("460x300")
        dialog.resizable(False, False)
        dialog.transient(self.window)
        dialog.grab_set()

        goal_label_to_type = dict(self.GOAL_TYPES)
        default_type = next((label for label, kind in goal_label_to_type.items() if existing and kind == existing["goal_type"]), "Best single result")
        goal_type_var = tk.StringVar(value=default_type)
        target_var = tk.StringVar(value=self._number(existing["target_value"]) if existing else "")
        outer = ttk.Frame(dialog, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=f"Goal for {summary['name']}", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Goal type").pack(anchor="w", pady=(12, 3))
        type_box = ttk.Combobox(outer, textvariable=goal_type_var, values=list(goal_label_to_type), state="readonly")
        type_box.pack(fill="x")
        unit_text = "sessions per week" if goal_label_to_type[default_type] == "weekly_sessions" else summary["tracking_unit"]
        unit_label = ttk.Label(outer, text=f"Target ({unit_text})", style="Muted.TLabel")
        unit_label.pack(anchor="w", pady=(10, 3))
        ttk.Entry(outer, textvariable=target_var).pack(fill="x")

        def update_unit(_event=None) -> None:
            kind = goal_label_to_type[goal_type_var.get()]
            unit = "sessions per week" if kind == "weekly_sessions" else summary["tracking_unit"]
            unit_label.configure(text=f"Target ({unit})")
        type_box.bind("<<ComboboxSelected>>", update_unit)

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", side="bottom", pady=(16, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
        def save() -> None:
            try:
                self.database.set_task_goal(task_id, goal_label_to_type[goal_type_var.get()], float(target_var.get()))
            except (ValueError, KeyError) as exc:
                messagebox.showerror("Check the goal", str(exc), parent=dialog)
                return
            dialog.destroy()
            self.refresh()
        ttk.Button(buttons, text="Save goal", style="Accent.TButton", command=save).pack(side="right", padx=(0, 8))
        apply_window_theme(dialog)

    def _remove_goal(self) -> None:
        summary = self._selected_summary()
        if not summary or summary.get("task_template_id") is None:
            return
        self.database.delete_task_goal(int(summary["task_template_id"]))
        self.refresh()

    def _draw_chart(self, history: list[dict] | None = None) -> None:
        if history is None:
            summary = self._selected_summary()
            if not summary:
                return
            history = self.database.get_task_result_history(summary["name"], summary["tracking_unit"], summary.get("task_template_id"))

        self.chart.delete("all")
        width = max(self.chart.winfo_width(), 300)
        height = max(self.chart.winfo_height(), 220)
        left, right, top, bottom = 48, width - 20, 18, height - 34
        values = [float(item["result_value"]) for item in reversed(history)]
        if not values:
            self.chart.create_text(width / 2, height / 2, text="No results yet", fill=COLORS["muted"], font=("Segoe UI", 10))
            return

        maximum = max(values)
        scale_max = maximum if maximum > 0 else 1.0
        for step in range(4):
            y = bottom - (bottom - top) * step / 3
            label_value = scale_max * step / 3
            self.chart.create_line(left, y, right, y, fill=COLORS["border"], dash=(2, 3))
            self.chart.create_text(left - 8, y, text=self._number(label_value), anchor="e", fill=COLORS["muted"], font=("Segoe UI", 8))

        points: list[float] = []
        if len(values) == 1:
            xs = [(left + right) / 2]
        else:
            xs = [left + (right - left) * index / (len(values) - 1) for index in range(len(values))]
        for x, value in zip(xs, values):
            y = bottom - (bottom - top) * value / scale_max
            points.extend((x, y))
        if len(values) > 1:
            self.chart.create_line(*points, fill=COLORS["blue"], width=3, smooth=True)
        for index, value in enumerate(values):
            x, y = points[index * 2], points[index * 2 + 1]
            self.chart.create_oval(x - 4, y - 4, x + 4, y + 4, fill=COLORS["blue"], outline=COLORS["white"], width=1)
        self.chart.create_text(left, height - 12, text="Older", anchor="w", fill=COLORS["muted"], font=("Segoe UI", 8))
        self.chart.create_text(right, height - 12, text="Newer", anchor="e", fill=COLORS["muted"], font=("Segoe UI", 8))

