$ErrorActionPreference = "Stop"

$taskName = "Random Reminder"
$scriptPath = Join-Path $PSScriptRoot "main.py"
$pythonw = Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe"

if (-not (Test-Path $pythonw)) {
    Write-Error "The app environment was not found. Run setup.bat first, then run this script again."
}

$action = New-ScheduledTaskAction `
    -Execute $pythonw `
    -Argument "`"$scriptPath`"" `
    -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Starts the Random Reminder tray application when you sign in." `
    -Force | Out-Null

Write-Host "Installed '$taskName'. It will start next time you sign in to Windows."
