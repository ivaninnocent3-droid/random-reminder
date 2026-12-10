$taskName = "Random Reminder"
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "Removed '$taskName' from Windows startup."
} else {
    Write-Host "No '$taskName' startup task was found."
}
