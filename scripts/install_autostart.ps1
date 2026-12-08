$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$FrontendDir = Join-Path $RepoRoot "frontend"
$FrontendDist = Join-Path $FrontendDir "dist"
$BackendDir = Join-Path $RepoRoot "backend"
$PythonW = Join-Path $BackendDir ".venv\Scripts\pythonw.exe"
$DesktopScript = Join-Path $BackendDir "desktop_app.py"

if (-not (Test-Path $FrontendDist)) {
    Write-Host "Building frontend production bundle (frontend/dist)..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    npm install
    npm run build
    Pop-Location
}

if (-not (Test-Path $PythonW)) {
    throw "Virtualenv pythonw.exe not found at $PythonW. Run: cd backend && python -m venv .venv && pip install -r requirements.txt"
}

$Action = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$DesktopScript`"" -WorkingDirectory $BackendDir
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName "ArisonOS" -Action $Action -Trigger $Trigger -Settings $Settings -Description "Arison OS Local-First AI Workstation (silent tray startup)" -Force | Out-Null
Write-Host "Registered Windows Scheduled Task 'ArisonOS' (silent pythonw.exe at logon)." -ForegroundColor Green
Write-Host "Start now without rebooting: & `"$PythonW`" `"$DesktopScript`"" -ForegroundColor Gray
