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


def price_pnl_pct(entry_price_sol: float, current_price_sol: float) -> float:
    if entry_price_sol <= 0:
        return 0.0
    return ((current_price_sol - entry_price_sol) / entry_price_sol) * 100.0


def evaluate_exit(
    position: Position,
    current_value_sol: float,
    now: datetime,
    trading: TradingConfig,
    curve_complete: bool = False,
    *,
    current_price_sol: float | None = None,
    sl_streak: int = 0,
) -> ExitSignal:
    """Evaluate exits using market price vs entry price when prices are available.

    Fees/slippage affect realized P&L at fill time, not the SL/TP trigger.
    """
    if current_price_sol is not None and position.entry_price_sol > 0:
        current_pct = price_pnl_pct(position.entry_price_sol, float(current_price_sol))
    else:
        current_pct = pnl_pct(position.entry_sol, current_value_sol)

    opened = parse_ts(position.opened_at)
    held = (now - opened).total_seconds()
    min_hold = max(float(getattr(trading, "min_hold_seconds", 0.0) or 0.0), 0.0)

    if curve_complete:
        return ExitSignal(True, "curva_completa", current_pct)

    # Max-hold always frees exposure, even during the SL/TP grace window.
    if held >= trading.max_hold_seconds:
        return ExitSignal(True, "tiempo_maximo", current_pct)

    if held < min_hold:
        return ExitSignal(False, "", current_pct)

    if current_pct >= trading.take_profit_pct:
        return ExitSignal(True, "take_profit", current_pct)

    needed = max(int(getattr(trading, "stop_loss_confirmations", 1) or 1), 1)
    if current_pct <= -abs(trading.stop_loss_pct):
        if sl_streak + 1 >= needed:
            return ExitSignal(True, "stop_loss", current_pct)
        return ExitSignal(False, "", current_pct)

    return ExitSignal(False, "", current_pct)
