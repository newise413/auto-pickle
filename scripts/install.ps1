# auto-pickle installer for Windows (PowerShell 5.1 and PowerShell 7+).
#
#   .\scripts\install.ps1                          create .venv, install, init
#   .\scripts\install.ps1 -Browser                 also install Playwright Chromium
#   .\scripts\install.ps1 -Service                 register a Scheduled Task
#   .\scripts\install.ps1 -DryRun                  print the plan only
#
# Re-running keeps an existing .venv, config.json and queue.

[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$Browser,
    [switch]$Service,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

function Write-Step($message) { Write-Host "==> $message" -ForegroundColor Cyan }
function Invoke-Step {
    param([string]$Description, [scriptblock]$Action)
    if ($DryRun) {
        Write-Host "    [dry-run] $Description" -ForegroundColor DarkGray
        return
    }
    & $Action
    if ($LASTEXITCODE -ne 0 -and $null -ne $LASTEXITCODE) {
        throw "step failed ($LASTEXITCODE): $Description"
    }
}

# --- locate a Python 3.10+ ---------------------------------------------------
$python = $null
foreach ($candidate in @('python', 'py')) {
    $command = Get-Command $candidate -ErrorAction SilentlyContinue
    if (-not $command) { continue }
    $probeArgs = if ($candidate -eq 'py') { @('-3', '-c') } else { @('-c') }
    try {
        $version = & $candidate @probeArgs 'import sys; print("%d.%d" % sys.version_info[:2])' 2>$null
        if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]'3.10') { $python = $candidate; break }
    } catch { }
}
if (-not $python) {
    throw 'Python 3.10+ was not found. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".'
}

$Root = (Resolve-Path $Root).Path
$venv = Join-Path $Root '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'
$cli = Join-Path $venv 'Scripts\auto-pickle.exe'

Write-Step "bridge root: $Root"
Write-Step "python: $python"

if (-not (Test-Path $venvPython)) {
    Write-Step 'creating virtual environment in .venv'
    Invoke-Step 'python -m venv .venv' { & $python -m venv $venv }
} else {
    Write-Step 'virtual environment already exists'
}

Write-Step 'installing auto-pickle'
Invoke-Step 'upgrade pip' { & $venvPython -m pip install --upgrade pip }
if ($Browser) {
    Invoke-Step 'pip install -e .[browser]' { & $venvPython -m pip install -e "$Root[browser]" }
    Write-Step 'downloading Chromium for Playwright'
    Invoke-Step 'playwright install chromium' { & $venvPython -m playwright install chromium }
} else {
    Invoke-Step 'pip install -e .' { & $venvPython -m pip install -e $Root }
}

$configExample = Join-Path $Root 'config.example.json'
$config = Join-Path $Root 'config.json'
if ((-not (Test-Path $config)) -and (Test-Path $configExample)) {
    Write-Step 'writing config.json from config.example.json'
    Invoke-Step 'copy config.example.json' { Copy-Item $configExample $config }
}

Write-Step 'preparing the queue'
Invoke-Step 'auto-pickle init' { & $cli --root $Root init }

if ($Service) {
    Write-Step 'registering a Scheduled Task'
    Invoke-Step 'install-scheduled-task.ps1' { & (Join-Path $Root 'scripts\install-scheduled-task.ps1') -Root $Root }
}

Write-Step 'running doctor'
if ($DryRun) {
    Write-Host "    [dry-run] auto-pickle --root $Root doctor" -ForegroundColor DarkGray
} else {
    & $cli --root $Root doctor
    if ($LASTEXITCODE -ne 0) { Write-Host 'doctor reported a failure; see the fixes above.' -ForegroundColor Yellow }
}

Write-Host @"

Next:
  1. Set your webhook (optional):  Add-Content .env 'AUTO_PICKLE_WEBHOOK_URL=...'
  2. Make the queue repository private, then push it.
  3. Queue a first job:
       $cli --root $Root submit --kind claude_task --title hello --set prompt='say hello'
  4. Run one tick:
       $cli --root $Root run --once
"@
