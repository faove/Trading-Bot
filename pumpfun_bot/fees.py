"""Configurable fee stack for simulated (and reported) trades."""

from __future__ import annotations

from dataclasses import dataclass

from pumpfun_bot.config import FeeConfig, TradingConfig
from pumpfun_bot.curve import simulate_buy_tokens, simulate_sell_sol
from pumpfun_bot.models import CurveQuote


@dataclass
class FeeBreakdown:
    protocol_fee_sol: float = 0.0
    platform_fee_sol: float = 0.0
    priority_fee_sol: float = 0.0
    network_fee_sol: float = 0.0
    extra_slippage_sol: float = 0.0

    @property
    def total_sol(self) -> float:
        return (
            self.protocol_fee_sol
            + self.platform_fee_sol
            + self.priority_fee_sol
            + self.network_fee_sol
            + self.extra_slippage_sol
        )


def _bps_amount(notional: float, bps: int) -> float:
    return max(float(notional), 0.0) * (max(int(bps), 0) / 10_000.0)


def _extra_slip_pct(fees: FeeConfig, trading: TradingConfig) -> float:
    """Small sim haircut. trading.slippage_pct is a live max tolerance, not a cost."""
    configured = getattr(fees, "extra_slippage_pct", None)
    if configured is None:
        return 1.0
    return max(float(configured), 0.0)


def simulate_buy_with_fees(
    quote: CurveQuote,
    amount_sol: float,
    *,
    fees: FeeConfig,
    trading: TradingConfig,
) -> tuple[float, float, FeeBreakdown, float]:
    """Return tokens_out, avg_price, fees, total_sol_spent.

    Tokens come from constant-product impact of `amount_sol`, then a small
    configurable extra slippage haircut (default ~1%). `trading.slippage_pct`
    is NOT applied as a simulated cost.
    """
    protocol_bps = int(fees.pump_protocol_fee_bps)
    tokens, _avg_price = simulate_buy_tokens(
        quote.virtual_sol_reserves,
        quote.virtual_token_reserves,
        amount_sol,
        fee_bps=protocol_bps,
    )
    extra = _extra_slip_pct(fees, trading) / 100.0
    tokens_out = tokens * (1.0 - extra)
    protocol_fee = _bps_amount(amount_sol, protocol_bps)
    platform_fee = _bps_amount(amount_sol, fees.pumpportal_local_fee_bps)
    extra_slip_sol = max(amount_sol * extra, 0.0) if tokens > 0 else 0.0
    breakdown = FeeBreakdown(
        protocol_fee_sol=protocol_fee,
        platform_fee_sol=platform_fee,
        priority_fee_sol=float(trading.priority_fee_sol),
        network_fee_sol=float(fees.base_network_fee_sol),
        extra_slippage_sol=extra_slip_sol,
    )
    total_spent = (
        amount_sol
        + breakdown.platform_fee_sol
        + breakdown.priority_fee_sol
        + breakdown.network_fee_sol
    )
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
    """Net SOL after curve impact + small extra slip + platform/network/priority fees."""
    protocol_bps = int(fees.pump_protocol_fee_bps)
    gross_after_protocol = simulate_sell_sol(
        quote.virtual_sol_reserves,
        quote.virtual_token_reserves,
        token_amount,
        fee_bps=protocol_bps,
    )
    protocol_fee = gross_after_protocol * (
        protocol_bps / max(10_000 - protocol_bps, 1)
    )
    extra = _extra_slip_pct(fees, trading) / 100.0
    after_extra = gross_after_protocol * (1.0 - extra)
    extra_slip_sol = max(gross_after_protocol - after_extra, 0.0)
    platform_fee = _bps_amount(after_extra, fees.pumpportal_local_fee_bps)
    breakdown = FeeBreakdown(
        protocol_fee_sol=protocol_fee,
        platform_fee_sol=platform_fee,
        priority_fee_sol=float(trading.priority_fee_sol),
        network_fee_sol=float(fees.base_network_fee_sol),
        extra_slippage_sol=extra_slip_sol,
    )
    net = max(
        after_extra
        - breakdown.platform_fee_sol
        - breakdown.priority_fee_sol
        - breakdown.network_fee_sol,
        0.0,
    )
    return net, breakdown
