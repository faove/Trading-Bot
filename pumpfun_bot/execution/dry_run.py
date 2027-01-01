"""Simulated fills using bonding-curve math. Never touches a wallet."""

from __future__ import annotations

import uuid

from pumpfun_bot.config import FeeConfig, TradingConfig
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
        if quote is None or not quote.pricing_trusted or quote.complete:
            raise RuntimeError(
                (quote.reject_reason if quote is not None else "")
                or "se requiere cotización on-chain SOL confiable para simular la compra"
            )
        tokens_out, avg_price, fees, _total_spent = simulate_buy_with_fees(
            quote,
            amount_sol,
            fees=self.fees,
            trading=self.trading,
        )
        if tokens_out <= 0:
            raise RuntimeError("simulated buy returned zero tokens")
        return Fill(
            mint=token.mint,
            side="buy",
            amount_sol=float(amount_sol),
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

    async def sell(
        self,
        position: Position,
        quote: CurveQuote | None,
        *,
        pool: str | None = None,
    ) -> Fill:
        del pool  # dry_run has no pool routing
        # Allow complete-curve exits when reserves are still present.
        if quote is None:
            raise RuntimeError("se requiere cotización para simular la venta")
        if not quote.pricing_trusted and not quote.complete:
            raise RuntimeError(
                quote.reject_reason
                or "se requiere cotización on-chain SOL confiable para simular la venta"
            )
        if quote.virtual_sol_reserves <= 0 or quote.virtual_token_reserves <= 0:
            raise RuntimeError("reservas de curva insuficientes para simular la venta")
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
