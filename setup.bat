@echo off
cd /d "%~dp0"
echo Creating the Random Reminder Python environment...
py -3 -m venv .venv
if errorlevel 1 (
    echo Could not create the virtual environment. Check that Python 3.10+ and the Python launcher are installed.
    pause
    exit /b 1
)
echo Installing dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 pause
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Dependency installation failed. Check your internet connection and try again.
    pause
    exit /b 1
)
echo.
echo Setup complete. Double-click run.bat to launch Random Reminder.
pause
