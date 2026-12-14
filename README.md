# Random Reminder

A Windows system-tray app with a dark navy and blue interface. It asks for your availability once per day, schedules random activities in free periods, and reminds you when they are due.

## What it does

- Starts when you sign in to Windows (after running the included startup installer).
- Prompts you to enter your available day and any busy periods if you have not planned today yet.
- Randomly schedules up to eight tasks, with a default of four and a default 60-minute minimum gap.
- Avoids busy periods and makes sure each task's estimated duration fits in a free period.
- Shows a Windows toast and an in-app popup when a task is due.
- Lets you complete, snooze for 15 minutes, or skip a reminder.
- Keeps today's schedule and completion history in a local SQLite database.
- Includes a task manager to add, edit, enable, disable and delete activities, with duration, selection-weight and result-tracking settings.
- Prompts for a task-specific result when completing tracked activities (for example, pull-up reps, plank seconds or walking minutes).
- Includes a Progress & history view with sessions, totals, averages, personal bests, editable entries, notes and a trend chart for each tracked activity.
- Lets you manually add a completed activity, correct a result or date, and remove an accidental session.
- Supports personal goals for best single result, weekly totals and sessions per week.
- Uses configurable recovery groups and rest periods to avoid scheduling similar demanding activities too close together.
- Lets you rank every task by importance using Move up / Move down in Manage tasks; higher-ranked activities are favoured in normal schedules.
- If you change today's availability, intelligently reschedules only the unfinished reminders, gives higher-priority tasks the first choice of remaining slots, and preserves completed work and logged results.
- Continues running in the system tray when its windows are closed.
- Uses a Windows single-instance mutex so launching it twice does not create duplicate tray icons.
- Uses a dark navy interface with blue primary actions and high-contrast white text.

The default tasks include pull-ups, press-ups, squats, planks, mobility breaks, short walks, reading, learning, desk tidying and water breaks. Tracked tasks start with sensible result units: reps, seconds, minutes or glasses. You can change a task's result unit in **Manage tasks**, or leave it blank to complete it without a result prompt. Exercise tasks also have default recovery groups and rest periods (8 hours for upper/lower body, 4 hours for core). Adjust these in **Manage tasks**: tasks with the same recovery group are held back after recent completed work until the longest applicable rest period has passed. The scheduler also avoids putting two tasks from the same recovery group inside one another's recovery window. In **Manage tasks**, the list is ordered by importance; select an activity and use **Move up** or **Move down** to reorder it. The first task is highest priority. Normal plans favour higher-ranked activities while retaining randomness; rescheduling uses a strict priority-first selection and gives higher-priority tasks earlier remaining slots. Exercise suggestions are deliberately written as manageable sets rather than repeated maximum-effort tests.

## Requirements

- Windows 10 or Windows 11
- Python 3.10 or later
- Internet access only to install the Python dependencies; the app itself works locally

## Install and run

1. Extract this folder somewhere that will stay on your computer, such as `C:\Users\<you>\Apps\random-reminder`. Do not move it after enabling startup.
2. Double-click `setup.bat`. This creates a local Python virtual environment and installs the dependencies into it.
3. Double-click `run.bat` to start the app without leaving a console window open. For troubleshooting, use `run_debug.bat` to run it in a visible console.
4. The daily availability window should appear. Enter your available hours, add busy periods, and generate the schedule.
5. The app then sits in the system tray. Right-click its icon to open the dashboard, update today's availability, manage tasks, or exit.

You can also start it silently from PowerShell with `.\.venv\Scripts\pythonw.exe main.py`. For console output while troubleshooting, use `.\.venv\Scripts\python.exe main.py`.

## Start automatically when you sign in

Run PowerShell as your normal Windows user (administrator privileges should not be needed) and execute:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\install_startup.ps1
```

The installer uses the project's virtual environment and registers a Windows Task Scheduler task called **Random Reminder**. The app also prevents a manually launched copy from running alongside the startup copy. It will start the tray app at your next Windows sign-in. To remove it, run:

```powershell
.\uninstall_startup.ps1
```

If you prefer to start it manually, you do not need to run the startup installer.

## Data and logs

The database and log file are stored outside the project folder:

- `%LOCALAPPDATA%\RandomReminder\reminders.db`
- `%LOCALAPPDATA%\RandomReminder\app.log`

This means updating or replacing the project folder will not normally delete your schedule history. The app does not upload your availability or activity history anywhere.

## Scheduling rules

- Candidate reminder times are selected in five-minute increments.
- Reminders are scheduled only inside the available day and outside busy periods.
- A task must fit inside its free interval based on its estimated duration.
- The minimum gap is measured between reminder start times.
- Overlapping busy periods are merged.
- If the requested number of reminders cannot fit, the app creates a smaller valid schedule and tells you.
- A reminder that is more than 25 minutes overdue when the app next checks is marked as missed rather than being delivered unexpectedly much later.
- Upcoming reminders can be manually reordered using Move earlier and Move later. This swaps their scheduled notification times while preserving availability, minimum-gap and recovery constraints.

## Run the scheduler tests

From this folder:

```powershell
py -3 -m unittest discover -s tests -v
```

The tests cover time parsing, merging busy periods, avoiding busy windows, minimum spacing, recovery-aware and priority-aware scheduling, task duration constraints, task ordering and movement, safe same-day rescheduling that preserves completed results, task-template management, manual and reminder-based session logging, editing and deleting results, personal goals, performance summaries and database migrations.

## Current limitations

- Task templates can be managed through the system-tray menu. Changes affect newly generated schedules; already-created reminders keep the task details and tracking unit they were created with.
- Updating availability after creating today's plan asks for confirmation, marks only pending/notified reminders as replaced, and generates a new schedule for the remaining time. Completed, skipped and missed reminders are preserved; completed task results and manual sessions are never deleted. Tasks already completed today are not selected again.
- Priority order applies immediately to future plans. To apply a changed task order to the rest of today's plan, open **Plan today's availability** and save the plan to reschedule the remainder.
- Completing a tracked reminder opens a result prompt. You can save the number or complete without logging it. Only saved results appear in Progress & history. The Progress window also allows manual entries and edits to tracked sessions.
- Personal goals are per task template: best single result, weekly total, or number of logged sessions per week. Weekly periods start on Monday.
- Recovery-aware scheduling uses completed reminders (including completions without a result) and manually logged sessions from the last seven days. It only compares tasks that share a configured recovery group.
- The Windows toast is a quick notification. Complete / Snooze / Skip buttons are provided in the app's popup window and dashboard.
- If Windows is asleep or the app is closed at a scheduled time, reminders over 25 minutes old are marked missed when the app next runs.
- Google Calendar and phone/ntfy integration are not included in this first version.
