# One scheduled run of the gold signal bot on the Windows VPS.
# Started every 15 min by the "TradingAssistantBot" task (via run_vps.vbs, hidden).
#  1. git pull (fast-forward only, never prompts for a login)
#  2. load .env from the repo folder (Telegram + account settings, never printed)
#  3. python run_bot.py, output appended to data\vps_run.log

$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$log = Join-Path $repo "data\vps_run.log"
New-Item -ItemType Directory -Force (Join-Path $repo "data") | Out-Null

# Keep the log small: move it aside once it passes 5 MB.
if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5MB)) {
    Move-Item -Force $log "$log.old"
}

function Write-Log([string]$text) {
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $log -Value "[$stamp] $text" -Encoding utf8
}

Write-Log "=== run start ==="

# --- 1. update from GitHub (no interactive sign-in window, ever) ---
$env:GIT_TERMINAL_PROMPT = "0"
$env:GCM_INTERACTIVE = "never"
$pull = cmd /c "git pull --ff-only -q 2>&1"
if ($LASTEXITCODE -ne 0) {
    Write-Log "git pull failed (running the current code): $pull"
}

# --- 2. load .env (KEY=VALUE lines; # comments ignored) ---
$envFile = Join-Path $repo ".env"
if (-not (Test-Path $envFile)) {
    Write-Log "No .env in $repo - copy vps\.env.example to .env and fill it in. Stopping."
    exit 1
}
foreach ($line in Get-Content $envFile) {
    $t = $line.Trim()
    if ($t -eq "" -or $t.StartsWith("#") -or -not $t.Contains("=")) { continue }
    $i = $t.IndexOf("=")
    $key = $t.Substring(0, $i).Trim()
    $val = $t.Substring($i + 1).Trim().Trim('"').Trim("'")
    if ($key -match '^[A-Za-z_][A-Za-z0-9_]*$') {
        Set-Item -Path "Env:$key" -Value $val
    }
}
# VPS signal history goes to an untracked file so git pull is never blocked.
if (-not $env:SIGNAL_LOG_PATH) { $env:SIGNAL_LOG_PATH = "data\signal_log_vps.csv" }
$env:PYTHONIOENCODING = "utf-8"

# --- 3. run the bot ---
# BOT_PYTHON in .env picks another interpreter; default = the py launcher setup used.
$py = if ($env:BOT_PYTHON) { "`"$($env:BOT_PYTHON)`"" } else { "py -3" }
cmd /c "$py run_bot.py >> `"$log`" 2>&1"
Write-Log "=== run end (exit $LASTEXITCODE) ==="
