from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from src.advisor import build_advice
from src.broker_guardrails import BrokerSpec, evaluate_trade_feasibility
from src.candle_alert import check_large_candle
from src.context_sources import get_external_gold_news, get_gold_news, get_macro_snapshot, score_gold_news_sentiment
from src.economic_calendar import get_high_impact_blackout, get_next_high_impact_event
from src.indicators import add_indicators
from src.journal import get_journal_stats, load_journal
from src.market_data import get_gold_data
from src.notifier import send_telegram
from src.signal_tracker import log_signal, resolve_open_signals


def _env_float(name: str, default: float) -> float:
    value = os.environ.get(name, "")
    return float(value) if value else default


def build_message(
    now: datetime,
    execution_signal: str,
    downgraded: bool,
    advice,
    feasibility,
    effective_entry: float,
    stop_loss: float,
    take_profit: float,
    contract_size_oz_per_lot: float,
    blackout_reason: str = "",
    upcoming_event_note: str = "",
) -> str:
    signal_line = f"<b>Signal: {execution_signal}</b>"
    if downgraded:
        signal_line += " (downgraded from advisor by guardrails)"

    price_label = f"{execution_signal.capitalize()} When Price is" if execution_signal != "WAIT" else "Reference Price"

    # `effective_entry`, `stop_loss`, and `take_profit` are the plain advisor numbers --
    # no buffer or adjustment of any kind. Every derived number below is measured from
    # these same values, and the position size / risk were sized off them too, so the
    # whole message describes one coherent trade.
    stop_distance = abs(effective_entry - stop_loss)
    target_distance = abs(take_profit - effective_entry)

    lots = feasibility.rounded_lots
    size_oz = lots * contract_size_oz_per_lot

    if feasibility.tradable:
        risk_line = f"Risk: ${feasibility.effective_risk_usd:,.2f} ({feasibility.effective_risk_pct:.2f}%)"
    else:
        risk_line = f"Not placeable within risk cap — {feasibility.reason}"

    display_time = now + timedelta(hours=8)

    message = (
        f"<b>Gold Signal — {display_time.strftime('%Y-%m-%d %H:%M')} PHT</b>\n\n"
        f"{signal_line}\n"
        f"Trend: {advice.trend} | Confidence: {advice.confidence}%\n\n"
        f"Lot(s): {lots:.2f}\n"
        f"{price_label}: ${effective_entry:,.2f}\n"
        f"Take Profit Level: ${take_profit:,.2f}\n"
        f"Stop Loss Level: ${stop_loss:,.2f}\n"
        f"Entry - SL: ${stop_distance:,.2f}\n"
        f"TP - Entry: ${target_distance:,.2f}\n\n"
        f"{risk_line}\n"
        f"Suggested Size: {size_oz:,.2f} oz"
    )
    if feasibility.note:
        message += f"\nNote: {feasibility.note}"
    if blackout_reason:
        message += f"\nNote: Held for high-impact event — {blackout_reason}"
    elif upcoming_event_note:
        message += f"\nNote: Upcoming high-impact event — {upcoming_event_note}"
    return message


def main() -> None:
    now = datetime.now(timezone.utc)

    account_balance = _env_float("ACCOUNT_BALANCE", 64.18)
    risk_pct = _env_float("RISK_PCT", 0.5)
    confidence_floor = _env_float("CONFIDENCE_FLOOR", 65)
    adaptive_mode = os.environ.get("ADAPTIVE_MODE", "true").lower() != "false"

    xm_symbol = os.environ.get("XM_SYMBOL", "XAUUSD")
    contract_size = _env_float("CONTRACT_SIZE", 100.0)
    min_lot = _env_float("MIN_LOT", 0.01)
    lot_step = _env_float("LOT_STEP", 0.01)
    max_lot = _env_float("MAX_LOT", 50.0)
    spread_usd = _env_float("SPREAD_USD", 0.5)
    economic_calendar_check = os.environ.get("ECONOMIC_CALENDAR_CHECK", "true").lower() == "true"
    news_blackout_before_minutes = _env_float("NEWS_BLACKOUT_BEFORE_MINUTES", 120.0)
    news_blackout_after_minutes = _env_float("NEWS_BLACKOUT_AFTER_MINUTES", 60.0)
    news_upcoming_event_hours = _env_float("NEWS_UPCOMING_EVENT_HOURS", 24.0)
    candle_alert_enabled = os.environ.get("CANDLE_ALERT_ENABLED", "false").lower() == "true"
    candle_alert_min_length_usd = _env_float("CANDLE_ALERT_MIN_LENGTH_USD", 5.0)

    print("Fetching gold data (Swing 1h)...")
    raw_df = get_gold_data(period="1mo", interval="1h")
    if raw_df.empty:
        print("No market data returned, aborting run.")
        return

    analysis_df = add_indicators(raw_df).dropna().copy()
    if analysis_df.empty:
        print("Indicators not ready yet (insufficient lookback), aborting run.")
        return

    advice = build_advice(analysis_df, account_balance=account_balance, risk_pct=risk_pct)

    print("Fetching macro snapshot and news...")
    macro_df, macro_bias = get_macro_snapshot(period="1mo", interval="1d")
    yahoo_news = get_gold_news(limit=8)
    external_news = get_external_gold_news(limit_per_feed=4)
    news_df = yahoo_news
    if not external_news.empty:
        import pandas as pd

        news_df = pd.concat([yahoo_news, external_news], ignore_index=True).drop_duplicates(subset=["Headline"])
    news_sentiment = score_gold_news_sentiment(news_df)

    journal_df = load_journal()
    journal_stats = get_journal_stats(journal_df)

    effective_risk_pct = risk_pct
    effective_confidence_floor = confidence_floor
    if adaptive_mode:
        effective_risk_pct = min(risk_pct, journal_stats.recommended_risk_cap)
        effective_confidence_floor = max(confidence_floor, journal_stats.recommended_confidence_floor)

    spec = BrokerSpec(
        symbol=xm_symbol,
        contract_size_oz_per_lot=contract_size,
        min_lot=min_lot,
        lot_step=lot_step,
        max_lot=max_lot,
        spread_usd=spread_usd,
    )

    # Every signal is sized at half risk. Apply it to the risk budget *before* sizing
    # so lots, oz and $ risk in the message all describe one position.
    sizing_risk_pct = effective_risk_pct * 0.5

    # Plain advisor numbers, no adjustment. Distances, sizing and the logged signal all
    # use these same values.
    effective_entry = advice.entry
    final_stop_loss = advice.stop_loss

    feasibility = evaluate_trade_feasibility(
        account_balance=account_balance,
        risk_pct=sizing_risk_pct,
        entry=effective_entry,
        stop=final_stop_loss,
        spec=spec,
        max_risk_pct=effective_risk_pct,
    )

    source_alignment = True
    if advice.action == "BUY":
        source_alignment = macro_bias >= 0 and news_sentiment >= -10
    elif advice.action == "SELL":
        source_alignment = macro_bias <= 0 and news_sentiment <= 10

    blackout_reason = ""
    upcoming_event_note = ""
    if economic_calendar_check:
        print("Checking economic calendar for high-impact events...")
        in_blackout, blackout_reason = get_high_impact_blackout(
            now=now,
            before_minutes=news_blackout_before_minutes,
            after_minutes=news_blackout_after_minutes,
        )
        if in_blackout:
            print(f"[run_bot] High-impact event window active: {blackout_reason}")
        else:
            upcoming_event_note = get_next_high_impact_event(now=now, within_hours=news_upcoming_event_hours)
            if upcoming_event_note:
                print(f"[run_bot] Upcoming high-impact event: {upcoming_event_note}")

    execution_signal = advice.action
    if advice.action != "WAIT":
        if advice.confidence < effective_confidence_floor:
            execution_signal = "WAIT"
        if not feasibility.tradable:
            execution_signal = "WAIT"
        if adaptive_mode and journal_stats.loss_streak >= 2 and not source_alignment:
            execution_signal = "WAIT"
        if blackout_reason:
            execution_signal = "WAIT"

    downgraded = execution_signal != advice.action
    final_take_profit = advice.take_profit

    print("Resolving open tracked signals against fresh price data...")
    resolve_open_signals()

    if advice.action in ("BUY", "SELL"):
        log_signal(
            now=now,
            action=advice.action,
            entry=effective_entry,
            stop=final_stop_loss,
            target=final_take_profit,
            confidence=advice.confidence,
            trend=advice.trend,
            actionable=(execution_signal == advice.action),
        )

    message = build_message(
        now=now,
        execution_signal=execution_signal,
        downgraded=downgraded,
        advice=advice,
        feasibility=feasibility,
        effective_entry=effective_entry,
        stop_loss=final_stop_loss,
        take_profit=final_take_profit,
        contract_size_oz_per_lot=contract_size,
        blackout_reason=blackout_reason,
        upcoming_event_note=upcoming_event_note,
    )

    print("\n--- MESSAGE PREVIEW ---")
    try:
        print(message)
    except UnicodeEncodeError:
        print(message.encode("ascii", errors="replace").decode("ascii"))
    print("-----------------------\n")

    include_wait = os.environ.get("INCLUDE_WAIT_SIGNALS", "true").lower() == "true"
    only_send_buy = os.environ.get("ONLY_SEND_BUY", "true").lower() == "true"

    if only_send_buy and execution_signal != "BUY":
        print(f"[run_bot] ONLY_SEND_BUY is enabled and signal is {execution_signal}, skipping Telegram send.")
    elif execution_signal == "WAIT" and not include_wait:
        print("[run_bot] Signal is WAIT, skipping Telegram send.")
    else:
        send_telegram(message)

    if candle_alert_enabled:
        print("Checking 5M/15M candles for large range...")
        candle_alerts = []
        for interval, label in (("5m", "5M"), ("15m", "15M")):
            note = check_large_candle(interval=interval, min_length_usd=candle_alert_min_length_usd)
            if note:
                candle_alerts.append(f"{label} — {note}")

        if candle_alerts:
            alert_message = "<b>Large Candle Alert</b>\n\n" + "\n".join(candle_alerts)
            print("\n--- CANDLE ALERT ---")
            print(alert_message)
            print("--------------------\n")
            send_telegram(alert_message)


if __name__ == "__main__":
    main()
