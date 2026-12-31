"""Buy newly launched tokens that pass filters and risk limits."""

from __future__ import annotations

from pumpfun_bot.filters import evaluate_filters
from pumpfun_bot.models import Decision, NewToken
from pumpfun_bot.risk import can_open_position
from pumpfun_bot.strategies.base import Strategy, StrategyContext


class LaunchSniperStrategy(Strategy):
    name = "launch_sniper"

    def decide(self, token: NewToken, context: StrategyContext) -> Decision:
        skip_reason = evaluate_filters(token, context.config.filters)
        if skip_reason:
            return Decision(action="skip", reason=skip_reason, token=token)

        risk_reason = can_open_position(
            context.open_positions,
            context.config.trading.buy_amount_sol,
            context.config.trading,
            token.mint,
        )
        if risk_reason:
            return Decision(action="skip", reason=risk_reason, token=token)

        return Decision(
            action="buy",
            reason="pasa filtros y límites de riesgo",
            token=token,
            amount_sol=context.config.trading.buy_amount_sol,
        )
