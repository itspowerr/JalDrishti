param(
  [switch]$DryRun,
  [switch]$NoInteractive,
  [double]$Interval = 5,
  [int]$Duration = 0,
  [int]$IntrusionAfter = -1,
  [int]$OutageAfter = -1,
  [int]$OutageDuration = 60,
  [string]$LogPath,
  [Parameter(ValueFromRemainingArguments = $true)]
  [string[]]$Extra
)

Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force | Out-Null
Set-Location -LiteralPath $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
  if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -m venv .venv
  }
  else {
    & python -m venv .venv
  }
  if ($LASTEXITCODE -ne 0) {
    throw "Could not create .venv. Install Python 3.10+ from python.org."
  }
}

& $venvPython -c 'import paho.mqtt, dotenv' 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  & $venvPython -m pip install -r requirements.txt
  if ($LASTEXITCODE -ne 0) {
    throw "Could not install requirements.txt"
  }
}

if (-not $DryRun) {
  if (-not (Test-Path -LiteralPath ".env")) {
    Copy-Item -LiteralPath ".env.example" -Destination ".env"
    throw "Created .env from template. Add TB_TOKEN_NUWAKOT_NODE/RASUWA_NODE/BIDUR_NODE and rerun."
  }
  $check = @'
import os
import sys
from dotenv import load_dotenv

load_dotenv(dotenv_path=".env")
pairs = (
    ("TB_TOKEN_NUWAKOT_NODE", "TB_TOKEN_NODE1"),
    ("TB_TOKEN_RASUWA_NODE", "TB_TOKEN_NODE2"),
    ("TB_TOKEN_BIDUR_NODE", "TB_TOKEN_NODE3"),
)
missing = [primary for primary, fallback in pairs if not (os.getenv(primary, "").strip() or os.getenv(fallback, "").strip())]
if missing:
    print("Missing or empty: " + ", ".join(missing), file=sys.stderr)
    sys.exit(1)
'@
  $check | & $venvPython -
  if ($LASTEXITCODE -ne 0) {
    throw "Fix .env tokens and rerun."
  }
}

if (-not $LogPath) {
  $LogPath = & $venvPython -c 'import os; from dotenv import load_dotenv; load_dotenv(dotenv_path=".env"); print(os.getenv("LOG_PATH", "evidence/logs/demo.log"))'
}
$logFull = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot $LogPath))
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $logFull) | Out-Null
New-Item -ItemType File -Force -Path $logFull | Out-Null

if ([Environment]::UserInteractive) {
  $escapedLog = $logFull -replace "'", "''"
  $tailCmd = "Get-Content -Wait -Tail 200 -LiteralPath '$escapedLog'"
  Start-Process powershell -ArgumentList @('-NoExit', '-Command', "`"$tailCmd`"") | Out-Null
}

$simArgs = @('-m', 'src.simulator', '--interval', [string]$Interval, '--duration-s', [string]$Duration)
if (-not $NoInteractive) {
  $simArgs += '--interactive'
}
if ($DryRun) {
  $simArgs += '--dry-run'
}
if ($IntrusionAfter -ge 0) {
  $simArgs += @('--intrusion-after-s', [string]$IntrusionAfter)
}
if ($OutageAfter -ge 0) {
  $simArgs += @('--outage-after-s', [string]$OutageAfter, '--outage-duration-s', [string]$OutageDuration)
}
if ($Extra) {
  $simArgs += $Extra
}

if (-not $NoInteractive) {
  Write-Host "Live control mode. Type 'help' for commands. Logs are in a separate PowerShell window."
}

& $venvPython @simArgs
exit $LASTEXITCODE
