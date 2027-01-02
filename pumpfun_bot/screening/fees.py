"""Paper fee + slippage model for PumpSwap-style AMM fills."""

from __future__ import annotations

from dataclasses import dataclass

from pumpfun_bot.screening.settings import ScreeningFeeConfig


@dataclass
class PaperFeeBreakdown:
    amm_fee_sol: float = 0.0
    platform_fee_sol: float = 0.0
    priority_fee_sol: float = 0.0
    network_fee_sol: float = 0.0
    impact_sol: float = 0.0
    extra_slippage_sol: float = 0.0

    @property
    def total_sol(self) -> float:
        return (
            self.amm_fee_sol
            + self.platform_fee_sol
            + self.priority_fee_sol
            + self.network_fee_sol
            + self.impact_sol
            + self.extra_slippage_sol
        )


def _bps(notional: float, bps: int) -> float:
    return max(float(notional), 0.0) * (max(int(bps), 0) / 10_000.0)


def simulate_paper_buy(
    *,
    size_sol: float,
    mid_price_sol: float,
    liquidity_sol: float,
    fees: ScreeningFeeConfig,
) -> tuple[float, float, PaperFeeBreakdown, float]:
    """Return tokens_out, exec_price, fees, total_spent_sol (principal+cash fees)."""
    if size_sol <= 0 or mid_price_sol <= 0:
        return 0.0, 0.0, PaperFeeBreakdown(), 0.0

    # Approximate constant-product impact using SOL-side liquidity as reserve.
    sol_reserve = max(float(liquidity_sol), size_sol * 10.0, 1e-9)
    token_reserve = sol_reserve / mid_price_sol
    # AMM fee comes out of the input.
    amm_fee = _bps(size_sol, fees.amm_fee_bps)
    net_in = max(size_sol - amm_fee, 0.0)
    new_sol = sol_reserve + net_in
    new_tok = (sol_reserve * token_reserve) / new_sol if new_sol > 0 else token_reserve
    tokens_raw = max(token_reserve - new_tok, 0.0)
    ideal_tokens = size_sol / mid_price_sol
    impact_tokens = max(ideal_tokens - tokens_raw, 0.0)
    impact_sol = impact_tokens * mid_price_sol

    extra = max(float(fees.extra_slippage_pct), 0.0) / 100.0
    tokens_out = tokens_raw * (1.0 - extra)
    extra_slip_sol = size_sol * extra
    platform = _bps(size_sol, fees.platform_fee_bps)
    breakdown = PaperFeeBreakdown(
        amm_fee_sol=amm_fee,
        platform_fee_sol=platform,
        priority_fee_sol=float(fees.priority_fee_sol),
        network_fee_sol=float(fees.network_fee_sol),
        impact_sol=impact_sol,
        extra_slippage_sol=extra_slip_sol,
    )
    exec_price = (size_sol / tokens_out) if tokens_out > 0 else 0.0
    total_spent = size_sol + platform + breakdown.priority_fee_sol + breakdown.network_fee_sol
    return tokens_out, exec_price, breakdown, total_spent


def simulate_paper_sell(
    *,
    token_amount: float,
    mid_price_sol: float,
    liquidity_sol: float,
    fees: ScreeningFeeConfig,
) -> tuple[float, PaperFeeBreakdown]:
    """Return net SOL received and fee breakdown."""
    if token_amount <= 0 or mid_price_sol <= 0:
        return 0.0, PaperFeeBreakdown()

    sol_reserve = max(float(liquidity_sol), 1e-9)
    token_reserve = sol_reserve / mid_price_sol
    new_tok = token_reserve + token_amount
    new_sol = (sol_reserve * token_reserve) / new_tok if new_tok > 0 else sol_reserve
    gross = max(sol_reserve - new_sol, 0.0)
    ideal = token_amount * mid_price_sol
    impact_sol = max(ideal - gross, 0.0)

    amm_fee = _bps(gross, fees.amm_fee_bps)
    after_amm = max(gross - amm_fee, 0.0)
    extra = max(float(fees.extra_slippage_pct), 0.0) / 100.0
    after_extra = after_amm * (1.0 - extra)
    extra_slip = max(after_amm - after_extra, 0.0)
    platform = _bps(after_extra, fees.platform_fee_bps)
    breakdown = PaperFeeBreakdown(
        amm_fee_sol=amm_fee,
        platform_fee_sol=platform,
        priority_fee_sol=float(fees.priority_fee_sol),
        network_fee_sol=float(fees.network_fee_sol),
        impact_sol=impact_sol,
        extra_slippage_sol=extra_slip,
    )
    net = max(
        after_extra
        - breakdown.platform_fee_sol
        - breakdown.priority_fee_sol
        - breakdown.network_fee_sol,
        0.0,
    )
    return net, breakdown
