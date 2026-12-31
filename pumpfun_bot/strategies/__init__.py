"""Strategy registry. Add new strategies here later."""

from pumpfun_bot.strategies.base import Strategy, StrategyContext
from pumpfun_bot.strategies.launch_sniper import LaunchSniperStrategy

STRATEGIES = {
    LaunchSniperStrategy.name: LaunchSniperStrategy,
}


def build_strategy(name: str) -> Strategy:
    try:
        strategy_cls = STRATEGIES[name]
    except KeyError as exc:
        known = ", ".join(sorted(STRATEGIES))
        raise ValueError(f"unknown strategy '{name}'. Available: {known}") from exc
    return strategy_cls()


__all__ = ["Strategy", "StrategyContext", "LaunchSniperStrategy", "STRATEGIES", "build_strategy"]
