"""Configurable fee stack for simulated (and reported) trades."""

from __future__ import annotations

from dataclasses import dataclass

from pumpfun_bot.config import FeeConfig, TradingConfig
from pumpfun_bot.curve import PUMP_FEE_BPS, apply_slippage, simulate_buy_tokens, simulate_sell_sol
from pumpfun_bot.models import CurveQuote


@dataclass
class FeeBreakdown:
    protocol_fee_sol: float = 0.0
    platform_fee_sol: float = 0.0
    priority_fee_sol: float = 0.0
    network_fee_sol: float = 0.0

    @property
    def total_sol(self) -> float:
        return (
            self.protocol_fee_sol
            + self.platform_fee_sol
            + self.priority_fee_sol
            + self.network_fee_sol
        )


def _bps_amount(notional: float, bps: int) -> float:
    return max(float(notional), 0.0) * (max(int(bps), 0) / 10_000.0)


def simulate_buy_with_fees(
    quote: CurveQuote,
    amount_sol: float,
    *,
    fees: FeeConfig,
    trading: TradingConfig,
) -> tuple[float, float, FeeBreakdown, float]:
    """Return tokens_out, avg_price, fees, total_sol_spent."""
    protocol_bps = int(fees.pump_protocol_fee_bps)
    tokens, avg_price = simulate_buy_tokens(
        quote.virtual_sol_reserves,
        quote.virtual_token_reserves,
        amount_sol,
        fee_bps=protocol_bps,
    )
    # Slippage: fewer tokens received than ideal mid.
    slip = max(float(trading.slippage_pct), 0.0) / 100.0
    tokens_out = tokens * (1.0 - slip)
    protocol_fee = _bps_amount(amount_sol, protocol_bps)
    platform_fee = _bps_amount(amount_sol, fees.pumpportal_local_fee_bps)
    breakdown = FeeBreakdown(
        protocol_fee_sol=protocol_fee,
        platform_fee_sol=platform_fee,
        priority_fee_sol=float(trading.priority_fee_sol),
        network_fee_sol=float(fees.base_network_fee_sol),
    )
    total_spent = (
        amount_sol
        + breakdown.platform_fee_sol
        + breakdown.priority_fee_sol
        + breakdown.network_fee_sol
    )
    # Execution average uses principal only (fees are tracked separately).
    avg = (amount_sol / tokens_out) if tokens_out else 0.0
    return tokens_out, avg, breakdown, total_spent


def market_exit_value_sol(
    quote: CurveQuote,
    token_amount: float,
    *,
    protocol_fee_bps: int,
) -> float:
    """Curve exit value with protocol fee only (no platform/priority/slippage)."""
    return simulate_sell_sol(
        quote.virtual_sol_reserves,
        quote.virtual_token_reserves,
        token_amount,
        fee_bps=int(protocol_fee_bps),
    )


def simulate_sell_with_fees(
    quote: CurveQuote,
    token_amount: float,
    *,
    fees: FeeConfig,
    trading: TradingConfig,
) -> tuple[float, FeeBreakdown]:
    """Return net SOL received after curve/protocol/platform/network/priority fees + slippage."""
    protocol_bps = int(fees.pump_protocol_fee_bps)
    gross_after_protocol = simulate_sell_sol(
        quote.virtual_sol_reserves,
        quote.virtual_token_reserves,
        token_amount,
        fee_bps=protocol_bps,
    )
    # Approximate protocol fee share of the pre-fee sell for reporting.
    protocol_fee = gross_after_protocol * (
        protocol_bps / max(10_000 - protocol_bps, 1)
    )
    slipped = apply_slippage(gross_after_protocol, trading.slippage_pct, side="sell")
    platform_fee = _bps_amount(slipped, fees.pumpportal_local_fee_bps)
    breakdown = FeeBreakdown(
        protocol_fee_sol=protocol_fee,
        platform_fee_sol=platform_fee,
        priority_fee_sol=float(trading.priority_fee_sol),
        network_fee_sol=float(fees.base_network_fee_sol),
    )
    net = max(
        slipped
        - breakdown.platform_fee_sol
        - breakdown.priority_fee_sol
        - breakdown.network_fee_sol,
        0.0,
    )
    return net, breakdown
