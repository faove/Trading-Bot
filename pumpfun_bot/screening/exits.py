"""Simulated exit rules for paper screening positions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from pumpfun_bot.screening.models import PaperPosition
from pumpfun_bot.screening.settings import PaperExitConfig


@dataclass
class PaperExitSignal:
    should_exit: bool
    reason: str = ""
    sell_fraction: float = 1.0
    pnl_pct: float = 0.0
    close_position: bool = True


def _parse_ts(value: str) -> datetime:
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _price_pnl_pct(entry_price_sol: float, current_price_sol: float) -> float:
    if entry_price_sol <= 0:
        return 0.0
    return ((current_price_sol - entry_price_sol) / entry_price_sol) * 100.0


def evaluate_paper_exit(
    position: PaperPosition,
    current_price_sol: float,
    now: datetime,
    config: PaperExitConfig,
) -> PaperExitSignal:
    if current_price_sol <= 0 or position.entry_price_sol <= 0:
        return PaperExitSignal(False)

    pnl = _price_pnl_pct(position.entry_price_sol, current_price_sol)
    opened = _parse_ts(position.opened_at)
    if opened.tzinfo is None:
        opened = opened.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    held = (now - opened).total_seconds()

    if held >= config.hold_limit_seconds:
        return PaperExitSignal(
            True,
            reason="tiempo_maximo",
            sell_fraction=1.0,
            pnl_pct=pnl,
            close_position=True,
        )

    if held < config.min_hold_seconds:
        return PaperExitSignal(False, pnl_pct=pnl)

    # Hard stop vs entry (always).
    if pnl <= -abs(config.stop_loss_pct):
        return PaperExitSignal(
            True,
            reason="stop_loss",
            sell_fraction=1.0,
            pnl_pct=pnl,
            close_position=True,
        )

    # After partial TP: honor breakeven floor and trail the remainder only.
    if position.take_profit_taken:
        floor = position.stop_price_sol or position.entry_price_sol
        if floor > 0 and current_price_sol <= floor:
            return PaperExitSignal(
                True,
                reason="breakeven_stop",
                sell_fraction=1.0,
                pnl_pct=pnl,
                close_position=True,
            )
        peak = max(position.high_water_price_sol, position.entry_price_sol, current_price_sol)
        if peak > 0:
            drawdown_from_peak = ((current_price_sol - peak) / peak) * 100.0
            if drawdown_from_peak <= -abs(config.trailing_stop_pct):
                return PaperExitSignal(
                    True,
                    reason="trailing_stop",
                    sell_fraction=1.0,
                    pnl_pct=pnl,
                    close_position=True,
                )
        if pnl >= config.take_profit_pct:
            return PaperExitSignal(
                True,
                reason="take_profit",
                sell_fraction=1.0,
                pnl_pct=pnl,
                close_position=True,
            )
        return PaperExitSignal(False, pnl_pct=pnl)

    # Pre-TP: only hard SL + first partial TP (no trail yet).
    if pnl >= config.take_profit_pct:
        if 0 < config.take_profit_sell_fraction < 1:
            return PaperExitSignal(
                True,
                reason="take_profit_partial",
                sell_fraction=config.take_profit_sell_fraction,
                pnl_pct=pnl,
                close_position=False,
            )
        return PaperExitSignal(
            True,
            reason="take_profit",
            sell_fraction=1.0,
            pnl_pct=pnl,
            close_position=True,
        )

    return PaperExitSignal(False, pnl_pct=pnl)
