# One-time setup of the gold signal bot on the Windows VPS.
# Run in PowerShell from the repo folder:  powershell -ExecutionPolicy Bypass -File vps\setup_vps.ps1
#  - installs the Python packages the bot needs
#  - checks .env (names only, values are never printed)
#  - registers the "TradingAssistantBot" task: every 15 min, hidden
#  - does one run now so you can check Telegram

$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$taskName = "TradingAssistantBot"

Write-Host "Repo: $repo"

# 1. Python packages (only what run_bot.py needs, not the dashboard)
py -3 -m pip install --upgrade --quiet yfinance pandas numpy feedparser requests
if (-not $?) { Write-Host "pip install failed - is Python installed ('py -3')?"; exit 1 }

# 2. .env check
$envFile = Join-Path $repo ".env"
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $PSScriptRoot ".env.example") $envFile
    Write-Host "Created .env from the example. Open $envFile, fill in the values, then run this script again."
    exit 1
}
$missing = @()
foreach ($name in "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") {
    $line = Select-String -Path $envFile -Pattern "^\s*$name\s*=\s*\S" -Quiet
    if (-not $line) { $missing += $name }
}
if ($missing.Count -gt 0) {
    Write-Host ("Fill in these in .env first: " + ($missing -join ", "))
    exit 1
}
Write-Host ".env OK (Telegram token and chat id are set)."

# 3. Scheduled task: every 15 min, starting at the next quarter hour
$vbs = Join-Path $PSScriptRoot "run_vps.vbs"
$now = Get-Date
$start = $now.Date.AddHours($now.Hour).AddMinutes(([math]::Floor($now.Minute / 15) + 1) * 15).AddMinutes(1)
schtasks /Create /F /TN $taskName /SC MINUTE /MO 15 /ST $start.ToString("HH:mm") `
    /TR "wscript.exe `"$vbs`"" | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host "Could not create the scheduled task."; exit 1 }
Write-Host "Task '$taskName' created: every 15 min from $($start.ToString('HH:mm'))."

# 4. One run now
Write-Host "Running once now (about 1 minute)..."
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "run_vps.ps1")
Write-Host "Done. Check Telegram. Log: $repo\data\vps_run.log"
Get-Content (Join-Path $repo "data\vps_run.log") -Tail 15
