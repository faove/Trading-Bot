from pumpfun_bot.strategies.base import StrategyContext
from pumpfun_bot.strategies.launch_sniper import LaunchSniperStrategy
from tests.conftest import make_config, make_position, make_token


def test_strategy_buys_when_filters_and_risk_pass():
    cfg = make_config()
    strategy = LaunchSniperStrategy()
    decision = strategy.decide(make_token(), StrategyContext(cfg, []))
    assert decision.action == "buy"
    assert decision.amount_sol == cfg.trading.buy_amount_sol


def test_strategy_skips_failed_filter():
    cfg = make_config()
    strategy = LaunchSniperStrategy()
    decision = strategy.decide(
        make_token(market_cap_sol=1.0),
        StrategyContext(cfg, []),
    )
    assert decision.action == "skip"


def test_strategy_skips_when_max_positions_reached():
    cfg = make_config()
    strategy = LaunchSniperStrategy()
    open_positions = [
        make_position(position_id="1", mint="aaa"),
        make_position(position_id="2", mint="bbb"),
    ]
    decision = strategy.decide(make_token(mint="ccc"), StrategyContext(cfg, open_positions))
    assert decision.action == "skip"
    assert "máximo de posiciones" in decision.reason
