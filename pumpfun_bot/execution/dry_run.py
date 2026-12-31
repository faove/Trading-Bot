"""Simulated fills using bonding-curve math. Never touches a wallet."""

from __future__ import annotations

import uuid

from pumpfun_bot.config import FeeConfig, TradingConfig
from pumpfun_bot.curve import quote_from_ui_reserves
from pumpfun_bot.execution.base import Executor
from pumpfun_bot.fees import simulate_buy_with_fees, simulate_sell_with_fees
from pumpfun_bot.models import CurveQuote, Fill, NewToken, Position


class DryRunExecutor(Executor):
    dry_run = True

    def __init__(
        self,
        trading: TradingConfig | None = None,
        fees: FeeConfig | None = None,
    ) -> None:
        self.trading = trading or TradingConfig()
        self.fees = fees or FeeConfig()

    async def buy(self, token: NewToken, amount_sol: float, quote: CurveQuote | None) -> Fill:
        if quote is not None and not quote.pricing_trusted:
            raise RuntimeError(
                quote.reject_reason or "cotización de curva no confiable para simulación"
            )
        curve = quote or quote_from_ui_reserves(
            token.mint,
            token.virtual_sol_reserves or 30.0,
            token.virtual_token_reserves or 1_073_000_000.0,
            is_mayhem_mode=bool(token.is_mayhem_mode),
        )
        if not curve.pricing_trusted:
            raise RuntimeError(
                curve.reject_reason or "cotización de curva no confiable para simulación"
            )
        tokens_out, avg_price, fees, total_spent = simulate_buy_with_fees(
            curve,
            amount_sol,
            fees=self.fees,
            trading=self.trading,
        )
        if tokens_out <= 0:
            raise RuntimeError("simulated buy returned zero tokens")
        return Fill(
            mint=token.mint,
            side="buy",
            amount_sol=total_spent,
            token_amount=tokens_out,
            price_sol=avg_price,
            signature=f"dryrun-buy-{uuid.uuid4().hex[:16]}",
            dry_run=True,
            fee_sol=fees.total_sol,
            platform_fee_sol=fees.platform_fee_sol,
            protocol_fee_sol=fees.protocol_fee_sol,
            priority_fee_sol=fees.priority_fee_sol,
            network_fee_sol=fees.network_fee_sol,
        )

    async def sell(self, position: Position, quote: CurveQuote | None) -> Fill:
        if quote is None:
            raise RuntimeError("simulated sell requires a trusted curve quote")
        if not quote.pricing_trusted:
            raise RuntimeError(
                quote.reject_reason or "cotización de curva no confiable para simulación"
            )
        exit_sol, fees = simulate_sell_with_fees(
            quote,
            position.token_amount,
            fees=self.fees,
            trading=self.trading,
        )
        price = (exit_sol / position.token_amount) if position.token_amount else 0.0
        return Fill(
            mint=position.mint,
            side="sell",
            amount_sol=exit_sol,
            token_amount=position.token_amount,
            price_sol=price,
            signature=f"dryrun-sell-{uuid.uuid4().hex[:16]}",
            dry_run=True,
            fee_sol=fees.total_sol,
            platform_fee_sol=fees.platform_fee_sol,
            protocol_fee_sol=fees.protocol_fee_sol,
            priority_fee_sol=fees.priority_fee_sol,
            network_fee_sol=fees.network_fee_sol,
        )
