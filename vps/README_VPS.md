# Run the gold signal bot on the Windows VPS

Runs `run_bot.py` every 15 minutes (hidden), pulling the latest code from GitHub first.
Telegram and account settings come from `.env` in the repo folder (never committed).

## Setup (once, on the VPS)

```powershell
git clone https://github.com/wyethmontz/trading-assistant.git C:\trading_assistant
cd C:\trading_assistant
powershell -ExecutionPolicy Bypass -File vps\setup_vps.ps1   # creates .env, stops
notepad .env                                                 # fill in Telegram + balance
powershell -ExecutionPolicy Bypass -File vps\setup_vps.ps1   # installs, schedules, runs once
```

## Day to day

- Log: `C:\trading_assistant\data\vps_run.log`
- Signal history (VPS): `data\signal_log_vps.csv`
- Code updates: push to GitHub `main`; the next run pulls them.
- Stop: `schtasks /Change /TN TradingAssistantBot /DISABLE` (enable: `/ENABLE`)
- Remove: `schtasks /Delete /TN TradingAssistantBot /F`
- Optional `.env` key `BOT_PYTHON` = full path of another python.exe (default `py -3`).
