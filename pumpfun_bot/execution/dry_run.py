"""Simulated fills using bonding-curve math. Never touches a wallet."""

from __future__ import annotations

import uuid

from pumpfun_bot.curve import quote_from_ui_reserves, simulate_buy_tokens, simulate_sell_sol
from pumpfun_bot.execution.base import Executor
from pumpfun_bot.models import CurveQuote, Fill, NewToken, Position


class DryRunExecutor(Executor):
    dry_run = True

    async def buy(self, token: NewToken, amount_sol: float, quote: CurveQuote | None) -> Fill:
        curve = quote or quote_from_ui_reserves(
            token.mint,
            token.virtual_sol_reserves or 30.0,
            token.virtual_token_reserves or 1_073_000_000.0,
        )
        tokens_out, avg_price = simulate_buy_tokens(
            curve.virtual_sol_reserves,
            curve.virtual_token_reserves,
            amount_sol,
        )
        if tokens_out <= 0:
            raise RuntimeError("simulated buy returned zero tokens")
        return Fill(
            mint=token.mint,
            side="buy",
            amount_sol=amount_sol,
            token_amount=tokens_out,
            price_sol=avg_price,
            signature=f"dryrun-buy-{uuid.uuid4().hex[:16]}",
            dry_run=True,
        )

    async def sell(self, position: Position, quote: CurveQuote | None) -> Fill:
        if quote is None:
            exit_sol = position.current_value_sol or position.entry_sol
            price = position.current_price_sol or position.entry_price_sol
        else:
            exit_sol = simulate_sell_sol(
                quote.virtual_sol_reserves,
                quote.virtual_token_reserves,
                position.token_amount,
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
        )
