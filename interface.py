"""Tkinter windows for daily setup, the dashboard and individual reminders."""
from __future__ import annotations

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
            text="Tell Random Reminder when you're unavailable. It will choose task times in the gaps.",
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
        tk.Spinbox(settings_row, from_=1, to=8, width=5, textvariable=self.task_count).pack(side="left", padx=(7, 22))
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
        ttk.Button(buttons, text="Generate today's schedule", style="Accent.TButton", command=self._save).pack(side="right", padx=(0, 8))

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
        if self.is_replacing_plan:
            confirmed = messagebox.askyesno(
                "Replace today's schedule?",
                "This will generate a new schedule and clear the completion status of today's existing reminders. Continue?",
                parent=self.window,
            )
            if not confirmed:
                return
        try:
            day_start = parse_time(self.day_start.get())
            day_end = parse_time(self.day_end.get())
            count = int(self.task_count.get())
            gap = int(self.min_gap.get())
            if day_start >= day_end:
                raise ValueError("Your day must end after it starts.")
            if not 1 <= count <= 8:
                raise ValueError("Choose between 1 and 8 tasks.")
            if not 15 <= gap <= 240:
                raise ValueError("Choose a minimum gap between 15 and 240 minutes.")
            for period in self.busy_periods:
                if period.start_minute < day_start or period.end_minute > day_end:
                    raise ValueError("One or more busy periods are outside your available day. Adjust or remove them.")
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Check your settings", str(exc), parent=self.window)
            return

        try:
            actual, requested = self.on_save(day_start, day_end, count, gap, self.busy_periods)
        except Exception as exc:  # Keep the setup window open if saving fails.
            messagebox.showerror("Couldn't create the schedule", str(exc), parent=self.window)
            return

        if actual < requested:
            messagebox.showwarning(
                "A smaller schedule was created",
                f"Only {actual} task(s) could fit while respecting your busy periods and minimum gap. You can widen your available day or reduce the minimum gap.",
                parent=self.window,
            )
        else:
            messagebox.showinfo("Today's schedule is ready", f"Your {actual} reminders have been scheduled. They'll appear at random times during your available periods.", parent=self.window)
        self.window.destroy()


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
        self.window.geometry("760x480")
        self.window.minsize(650, 400)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)

        outer = ttk.Frame(self.window, padding=16)
        outer.pack(fill="both", expand=True)
        top = ttk.Frame(outer)
        top.pack(fill="x")
        title_area = ttk.Frame(top)
        title_area.pack(side="left", fill="x", expand=True)
        ttk.Label(title_area, text="Today's reminders", style="Title.TLabel").pack(anchor="w")
        self.summary = ttk.Label(title_area, text="")
        self.summary.pack(anchor="w", pady=(3, 0))
        ttk.Button(top, text="Update availability", style="Accent.TButton", command=self.on_plan).pack(side="right", padx=(8, 0))
        ttk.Button(top, text="Progress & history", command=self.on_progress).pack(side="right", padx=(8, 0))
        ttk.Button(top, text="Refresh", command=self.refresh).pack(side="right")

        table_frame = ttk.Frame(outer)
        table_frame.pack(fill="both", expand=True, pady=14)
        columns = ("time", "task", "category", "status")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        self.table.heading("time", text="Time")
        self.table.heading("task", text="Task")
        self.table.heading("category", text="Category")
        self.table.heading("status", text="Status")
        self.table.column("time", width=75, anchor="center")
        self.table.column("task", width=280)
        self.table.column("category", width=130)
        self.table.column("status", width=120, anchor="center")
        self.table.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.bind("<Double-1>", lambda _event: self._action("complete"))

        actions = ttk.Frame(outer)
        actions.pack(fill="x")
        ttk.Button(actions, text="Complete", style="Accent.TButton", command=lambda: self._action("complete")).pack(side="left")
        ttk.Button(actions, text=f"Snooze {SNOOZE_MINUTES} min", command=lambda: self._action("snooze")).pack(side="left", padx=8)
        ttk.Button(actions, text="Skip", command=lambda: self._action("skip")).pack(side="left")
        ttk.Label(actions, text="Closing this window keeps the app running in the system tray.", style="Muted.TLabel").pack(side="right")

        apply_window_theme(self.window)
        self.refresh()
        self.window.lift()

    def refresh(self) -> None:
        today = date.today()
        plan = self.database.get_plan(today)
        reminders = self.database.get_reminders(today)
        counts = self.database.get_daily_counts(today)
        for item in self.table.get_children():
            self.table.delete(item)
        status_names = {
            "pending": "Scheduled",
            "notified": "Due now",
            "completed": "Completed",
            "skipped": "Skipped",
            "missed": "Missed",
        }
        for reminder in reminders:
            scheduled = datetime.fromisoformat(reminder["scheduled_at"])
            self.table.insert(
                "",
                "end",
                iid=str(reminder["id"]),
                values=(scheduled.strftime("%H:%M"), reminder["name"], reminder["category"].title(), status_names.get(reminder["status"], reminder["status"])),
            )
        if plan:
            window_text = f"Available {format_time(plan['day_start'])}–{format_time(plan['day_end'])}"
        else:
            window_text = "No schedule has been created for today yet."
        self.summary.configure(
            text=f"{window_text}   •   {counts['completed']}/{counts['total']} completed   •   {counts['skipped']} skipped"
        )

    def _action(self, action: str) -> None:
        selection = self.table.selection()
        if not selection:
            messagebox.showinfo("Select a reminder", "Select a reminder first.", parent=self.window)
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
        self.window.geometry("850x520")
        self.window.minsize(720, 440)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)

        outer = ttk.Frame(self.window, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Manage your tasks", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text=(
                "Choose which activities can be scheduled. Selection weight controls relative likelihood: "
                "1.0 is normal, 2.0 is roughly twice as likely."
            ),
            wraplength=800,
        ).pack(anchor="w", pady=(4, 12))

        table_frame = ttk.Frame(outer)
        table_frame.pack(fill="both", expand=True)
        columns = ("name", "category", "duration", "metric", "weight", "enabled")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        headings = {
            "name": "Task",
            "category": "Category",
            "duration": "Duration",
            "metric": "Record on completion",
            "weight": "Selection weight",
            "enabled": "Status",
        }
        widths = {"name": 220, "category": 125, "duration": 90, "metric": 135, "weight": 120, "enabled": 90}
        for column in columns:
            self.table.heading(column, text=headings[column])
            self.table.column(column, width=widths[column], anchor="w" if column in {"name", "category"} else "center")
        self.table.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.bind("<Double-1>", lambda _event: self._edit_selected())
        self.table.bind("<<TreeviewSelect>>", lambda _event: self._update_selection_buttons())

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill="x", pady=(12, 0))
        ttk.Button(toolbar, text="Add task", style="Accent.TButton", command=self._add_task).pack(side="left")
        ttk.Button(toolbar, text="Edit", command=self._edit_selected).pack(side="left", padx=(7, 0))
        self.toggle_button = ttk.Button(toolbar, text="Disable", command=self._toggle_selected)
        self.toggle_button.pack(side="left", padx=(7, 0))
        ttk.Button(toolbar, text="Delete", command=self._delete_selected).pack(side="left", padx=(7, 0))
        ttk.Button(toolbar, text="Close", command=self.window.destroy).pack(side="right")

        ttk.Label(
            outer,
            text=(
                "Task changes apply to new schedules. Today's existing reminders are kept; "
                "regenerate today's schedule from the availability window to use the changes today."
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
        for task in self.database.get_all_tasks():
            task_id = int(task["id"])
            self.tasks_by_id[task_id] = task
            self.table.insert(
                "",
                "end",
                iid=str(task_id),
                values=(
                    task["name"],
                    task["category"].title(),
                    f"{task['duration_minutes']} min",
                    task.get("tracking_unit") or "—",
                    f"{task['weight']:.1f}",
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
        else:
            self.toggle_button.configure(
                text="Disable" if task["enabled"] else "Enable",
                state="normal",
            )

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
        dialog.geometry("500x510")
        dialog.minsize(460, 480)
        dialog.transient(self.window)
        dialog.grab_set()

        name_var = tk.StringVar(value=task["name"] if task else "")
        category_var = tk.StringVar(value=task["category"] if task else "Exercise")
        duration_var = tk.StringVar(value=str(task["duration_minutes"] if task else 5))
        weight_var = tk.StringVar(value=f"{task['weight']:.1f}" if task else "1.0")
        tracking_unit_var = tk.StringVar(value=task.get("tracking_unit", "") if task else "")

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
                values = (
                    name_var.get(),
                    description.get("1.0", "end-1c"),
                    category_var.get(),
                    duration,
                    weight,
                    tracking_unit_var.get(),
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
        self.window.geometry("390x260")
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
        self.window = tk.Toplevel(root)
        self.window.title(f"Log {reminder['name']} — Random Reminder")
        self.window.geometry("430x285")
        self.window.resizable(False, False)
        self.window.transient(root)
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
    """Show recorded results, per-task summaries and recent history."""

    def __init__(self, root: tk.Tk, database: Database) -> None:
        self.database = database
        self.summaries: dict[str, dict] = {}
        self.window = tk.Toplevel(root)
        self.window.title("Progress & history — Random Reminder")
        self.window.geometry("1040x720")
        self.window.minsize(850, 600)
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
            text="See how your results build up across completed tasks.",
            style="Subtitle.TLabel",
        ).pack(anchor="w", pady=(3, 0))
        ttk.Button(header, text="Refresh", command=self.refresh).pack(side="right")

        ttk.Label(outer, text="Tracked activities", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(18, 7))
        summary_frame = ttk.Frame(outer)
        summary_frame.pack(fill="x")
        summary_columns = ("task", "metric", "sessions", "total", "average", "best", "last")
        self.summary_table = ttk.Treeview(
            summary_frame, columns=summary_columns, show="headings", height=7, selectmode="browse"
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

        lower = ttk.Frame(outer)
        lower.pack(fill="both", expand=True, pady=(16, 0))
        history_panel = ttk.Frame(lower)
        history_panel.pack(side="left", fill="both", expand=True)
        ttk.Label(history_panel, text="Recent sessions", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(0, 7))
        history_columns = ("date", "time", "result")
        self.history_table = ttk.Treeview(history_panel, columns=history_columns, show="headings", height=9)
        for column, heading_text, width in (
            ("date", "Date", 120), ("time", "Time", 90), ("result", "Result", 130)
        ):
            self.history_table.heading(column, text=heading_text)
            self.history_table.column(column, width=width, anchor="center")
        self.history_table.pack(fill="both", expand=True)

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
            wraplength=900,
        )
        self.empty_label.pack(anchor="w", pady=(12, 0))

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
                if not summaries else "Select an activity above to see individual sessions and its progress chart."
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

    def _clear_history(self) -> None:
        for item in self.history_table.get_children():
            self.history_table.delete(item)
        self.chart.delete("all")
        self.chart_title.configure(text="Progress over time")

    def _show_selected(self) -> None:
        selection = self.summary_table.selection()
        if not selection:
            self._clear_history()
            return
        summary = self.summaries.get(selection[0])
        if not summary:
            self._clear_history()
            return
        history = self.database.get_task_result_history(summary["name"], summary["tracking_unit"])
        for item in self.history_table.get_children():
            self.history_table.delete(item)
        for index, session in enumerate(history):
            completed_text = session["completed_at"] or session["scheduled_at"]
            completed = datetime.fromisoformat(completed_text)
            self.history_table.insert(
                "", "end", iid=str(index),
                values=(completed.strftime("%d %b %Y"), completed.strftime("%H:%M"),
                        f"{self._number(session['result_value'])} {session['tracking_unit']}"),
            )
        self.chart_title.configure(text=f"{summary['name']} — {summary['tracking_unit']}")
        self._draw_chart(history)

    def _draw_chart(self, history: list[dict] | None = None) -> None:
        if history is None:
            selection = self.summary_table.selection()
            if not selection:
                return
            summary = self.summaries.get(selection[0])
            if not summary:
                return
            history = self.database.get_task_result_history(summary["name"], summary["tracking_unit"])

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

