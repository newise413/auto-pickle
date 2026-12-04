# Register auto-pickle as a Windows Scheduled Task.
#
#   .\scripts\install-scheduled-task.ps1                     every 5 minutes
#   .\scripts\install-scheduled-task.ps1 -IntervalMinutes 1   every minute
#   .\scripts\install-scheduled-task.ps1 -Uninstall
#
# The task runs `run --once` with pythonw.exe, so no console window flashes.
# A recurring one-shot is more robust on Windows than a long-lived process:
# the task scheduler restarts it after a reboot, a crash or a missed window.
[CmdletBinding()]
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [int]$IntervalMinutes = 5,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$TaskName = 'auto-pickle'

if ($Uninstall) {
    & schtasks.exe /Delete /TN $TaskName /F 2>$null
    Write-Host "removed scheduled task '$TaskName'"
    return
}

$python = Join-Path $Root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) {
    $python = Join-Path $Root '.venv\Scripts\python.exe'
}
if (-not (Test-Path $python)) {
    throw "no virtualenv at $Root\.venv — run scripts\install.ps1 first"
}

$action = "`"$python`" -m auto_pickle --root `"$Root`" run --once"
$result = & schtasks.exe /Create /SC MINUTE /MO $IntervalMinutes /TN $TaskName /TR $action /F 2>&1
if ($LASTEXITCODE -ne 0) {
    throw "schtasks failed: $result`nCreate it manually in Task Scheduler with the action: $action"
}

Write-Host "registered scheduled task '$TaskName' (every $IntervalMinutes minute(s))"
Write-Host "run now:  schtasks /Run /TN $TaskName"
Write-Host "inspect:  schtasks /Query /TN $TaskName /V /FO LIST"
Write-Host "remove:   $PSScriptRoot\install-scheduled-task.ps1 -Uninstall"
