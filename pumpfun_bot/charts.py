"""Build dashboard chart series from tracked P&L and position prices."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

MAX_PNL_POINTS = 2000
MAX_PRICE_POINTS = 600
CANDLE_BUCKET_SECONDS = 5


def parse_iso_ts(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    text = str(value).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def unix_seconds(value: str | None) -> int:
    return int(parse_iso_ts(value).timestamp())


def cumulative_pnl_points(
    trades: list[dict[str, Any]],
    *,
    started_at: str | None = None,
    unrealized_pnl_sol: float = 0.0,
    now_ts: str | None = None,
) -> list[dict[str, Any]]:
    """Return Lightweight Charts line points for cumulative P&L in SOL."""
    ordered = sorted(
        trades,
        key=lambda trade: parse_iso_ts(str(trade.get("closed_at") or "")),
    )
    points: list[dict[str, Any]] = []
    cumulative = 0.0

    if started_at:
        start_time = unix_seconds(started_at)
        if ordered:
            first_close = unix_seconds(str(ordered[0].get("closed_at") or started_at))
            if start_time >= first_close:
                start_time = max(first_close - 1, 0)
        points.append(
            {
                "time": start_time,
                "value": 0.0,
                "realized_pnl_sol": 0.0,
                "unrealized_pnl_sol": 0.0,
            }
        )

    for trade in ordered:
        cumulative += float(trade.get("pnl_sol") or 0.0)
        close_time = unix_seconds(str(trade.get("closed_at") or ""))
        if points and close_time <= int(points[-1]["time"]):
            close_time = int(points[-1]["time"]) + 1
        points.append(
            {
                "time": close_time,
                "value": cumulative,
                "realized_pnl_sol": cumulative,
                "unrealized_pnl_sol": 0.0,
            }
        )

    now_value = cumulative + float(unrealized_pnl_sol or 0.0)
    now_time = unix_seconds(now_ts)
    if points and now_time <= int(points[-1]["time"]):
        now_time = int(points[-1]["time"]) + 1
    if not points or now_value != float(points[-1]["value"]) or now_time > int(points[-1]["time"]):
        points.append(
            {
                "time": now_time,
                "value": now_value,
                "realized_pnl_sol": cumulative,
                "unrealized_pnl_sol": float(unrealized_pnl_sol or 0.0),
            }
        )

    if len(points) > MAX_PNL_POINTS:
        points = points[-MAX_PNL_POINTS:]
    return points


def price_levels(
    *,
    entry_sol: float,
    token_amount: float,
    entry_price_sol: float,
    take_profit_pct: float,
    stop_loss_pct: float,
) -> dict[str, float]:
    amount = float(token_amount or 0.0)
    entry = float(entry_price_sol or 0.0)
    if amount > 0 and entry_sol:
        take_profit = (float(entry_sol) * (1.0 + float(take_profit_pct) / 100.0)) / amount
        stop_loss = (float(entry_sol) * (1.0 - abs(float(stop_loss_pct)) / 100.0)) / amount
    else:
        take_profit = entry * (1.0 + float(take_profit_pct) / 100.0)
        stop_loss = entry * (1.0 - abs(float(stop_loss_pct)) / 100.0)
    return {
        "entry_price_sol": entry,
        "take_profit_price_sol": take_profit,
        "stop_loss_price_sol": max(stop_loss, 0.0),
    }


def build_candles(
    samples: list[dict[str, Any]],
    *,
    bucket_seconds: int = CANDLE_BUCKET_SECONDS,
) -> list[dict[str, Any]]:
    """Aggregate price samples into OHLC candles for Lightweight Charts."""
    if not samples:
        return []
    bucket = max(int(bucket_seconds), 1)
    candles: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for sample in samples:
        stamp = int(sample["time"])
        price = float(sample["value"])
        bucket_time = stamp - (stamp % bucket)
        if current is None or int(current["time"]) != bucket_time:
            if current is not None:
                candles.append(current)
            current = {
                "time": bucket_time,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
            }
            continue
        current["high"] = max(float(current["high"]), price)
        current["low"] = min(float(current["low"]), price)
        current["close"] = price
    if current is not None:
        candles.append(current)
    return candles


def append_price_sample(
    series: list[dict[str, Any]],
    *,
    time: int,
    price_sol: float,
    limit: int = MAX_PRICE_POINTS,
) -> None:
    point = {"time": int(time), "value": float(price_sol)}
    if series and int(series[-1]["time"]) == point["time"]:
        series[-1] = point
    else:
        if series and point["time"] < int(series[-1]["time"]):
            point["time"] = int(series[-1]["time"]) + 1
        series.append(point)
    if len(series) > limit:
        del series[:-limit]
