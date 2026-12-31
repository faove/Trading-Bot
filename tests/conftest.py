from __future__ import annotations

from pumpfun_bot.config import AppConfig, FilterConfig, TradingConfig
from pumpfun_bot.models import NewToken, Position


def make_token(**overrides) -> NewToken:
    data = dict(
        mint="Mint111111111111111111111111111111111111111",
        name="Happy Cat",
        symbol="HCAT",
        creator="Creator11111111111111111111111111111111111",
        market_cap_sol=30.0,
        virtual_sol_reserves=31.0,
        virtual_token_reserves=1_040_000_000.0,
        initial_buy_sol=0.8,
        is_mayhem_mode=False,
    )
    data.update(overrides)
    return NewToken(**data)


def make_position(**overrides) -> Position:
    data = dict(
        position_id="pos-1",
        bot_id="pumpfun-launch-1",
        mint="Mint111111111111111111111111111111111111111",
        name="Happy Cat",
        symbol="HCAT",
        creator="Creator11111111111111111111111111111111111",
        entry_sol=0.01,
        token_amount=1000.0,
        entry_price_sol=0.00001,
        opened_at="2026-12-31T12:00:00+00:00",
        dry_run=True,
        buy_signature="dryrun-buy-test",
        current_value_sol=0.01,
    )
    data.update(overrides)
    return Position(**data)


def make_config(**overrides) -> AppConfig:
    cfg = AppConfig()
    cfg.filters = FilterConfig(
        min_market_cap_sol=28.0,
        max_market_cap_sol=80.0,
        min_virtual_sol_reserves=30.0,
        min_initial_buy_sol=0.0,
        max_initial_buy_sol=8.0,
        skip_mayhem_mode=False,
    )
    cfg.trading = TradingConfig(
        buy_amount_sol=0.01,
        max_open_positions=2,
        max_total_exposure_sol=0.02,
        take_profit_pct=25.0,
        stop_loss_pct=15.0,
        max_hold_seconds=60.0,
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg
