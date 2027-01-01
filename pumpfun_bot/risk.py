"""Position-count and SOL-exposure limits."""

from __future__ import annotations

from pumpfun_bot.config import TradingConfig
from pumpfun_bot.models import Position


def _counts_toward_exposure(position: Position) -> bool:
    return position.status in {"open", "stuck"}


def current_exposure_sol(positions: list[Position]) -> float:
    return sum(
        position.entry_sol for position in positions if _counts_toward_exposure(position)
    )


def can_open_position(
    positions: list[Position],
    buy_amount_sol: float,
    trading: TradingConfig,
    mint: str,
) -> str | None:
    open_positions = [
        position for position in positions if _counts_toward_exposure(position)
    ]
    if any(position.mint == mint for position in open_positions):
        return "ya hay una posición abierta en este token"
    if len(open_positions) >= trading.max_open_positions:
        return f"máximo de posiciones abiertas ({trading.max_open_positions})"
    exposure = current_exposure_sol(open_positions)
    if exposure + buy_amount_sol > trading.max_total_exposure_sol + 1e-12:
        return (
            f"exposición total {exposure + buy_amount_sol:.4f} SOL "
            f"> máximo {trading.max_total_exposure_sol:.4f} SOL"
        )
    if buy_amount_sol <= 0:
        return "el importe de compra debe ser mayor que 0"
    return None
