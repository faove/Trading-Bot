"""Take-profit, stop-loss, and max-hold exit rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from pumpfun_bot.config import TradingConfig
from pumpfun_bot.models import Position


@dataclass
class ExitSignal:
    should_exit: bool
    reason: str = ""
    pnl_pct: float = 0.0


def parse_ts(value: str) -> datetime:
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def pnl_pct(entry_sol: float, current_value_sol: float) -> float:
    if entry_sol <= 0:
        return 0.0
    return ((current_value_sol - entry_sol) / entry_sol) * 100.0


def evaluate_exit(
    position: Position,
    current_value_sol: float,
    now: datetime,
    trading: TradingConfig,
    curve_complete: bool = False,
) -> ExitSignal:
    current_pct = pnl_pct(position.entry_sol, current_value_sol)
    if curve_complete:
        return ExitSignal(True, "curva_completa", current_pct)
    if current_pct >= trading.take_profit_pct:
        return ExitSignal(True, "take_profit", current_pct)
    if current_pct <= -abs(trading.stop_loss_pct):
        return ExitSignal(True, "stop_loss", current_pct)
    opened = parse_ts(position.opened_at)
    held = (now - opened).total_seconds()
    if held >= trading.max_hold_seconds:
        return ExitSignal(True, "tiempo_maximo", current_pct)
    return ExitSignal(False, "", current_pct)
