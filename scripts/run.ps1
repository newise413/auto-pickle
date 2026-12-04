# Start the worker in the foreground with the project virtualenv.
#   .\scripts\run.ps1 -Once
[CmdletBinding()]
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [switch]$Once,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Extra
)

$python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "no virtualenv at $Root\.venv — run scripts\install.ps1 first"
}

$arguments = @('-m', 'auto_pickle', '--root', $Root, 'run')
if ($Once) { $arguments += '--once' }
if ($Extra) { $arguments += $Extra }

Push-Location $Root
try {
    & $python @arguments
} finally {
    Pop-Location
}
