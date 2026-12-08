$ErrorActionPreference = "SilentlyContinue"
$Task = Get-ScheduledTask -TaskName "ArisonOS"
if ($null -ne $Task) {
    Unregister-ScheduledTask -TaskName "ArisonOS" -Confirm:$false
    Write-Host "Removed Windows Scheduled Task 'ArisonOS'." -ForegroundColor Green
} else {
    Write-Host "Scheduled Task 'ArisonOS' was not found." -ForegroundColor Yellow
}
