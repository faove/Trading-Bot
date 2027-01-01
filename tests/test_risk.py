import pytest

from pumpfun_bot.risk import can_open_position, current_exposure_sol
from tests.conftest import make_config, make_position


def test_allows_first_position():
    cfg = make_config()
    assert can_open_position([], 0.01, cfg.trading, "mint-a") is None


def test_blocks_duplicate_mint():
    cfg = make_config()
    positions = [make_position(mint="mint-a")]
    reason = can_open_position(positions, 0.01, cfg.trading, "mint-a")
    assert reason == "ya hay una posición abierta en este token"


def test_blocks_max_open_positions():
    cfg = make_config()
    positions = [
        make_position(position_id="1", mint="mint-a"),
        make_position(position_id="2", mint="mint-b"),
    ]
    reason = can_open_position(positions, 0.01, cfg.trading, "mint-c")
    assert reason is not None
    assert "máximo de posiciones" in reason


def test_blocks_max_exposure():
    cfg = make_config()
    cfg.trading.max_open_positions = 5
    cfg.trading.max_total_exposure_sol = 0.015
    positions = [make_position(entry_sol=0.01)]
    reason = can_open_position(positions, 0.01, cfg.trading, "mint-z")
    assert reason is not None
    assert "exposición" in reason


def test_exposure_ignores_closed_positions():
    positions = [
        make_position(position_id="1", entry_sol=0.01, status="open"),
        make_position(position_id="2", entry_sol=0.05, status="closed"),
    ]
    assert current_exposure_sol(positions) == 0.01


def test_three_principal_buys_fit_under_default_cap():
    """buy 0.01 × 3 with max_total_exposure_sol 0.03 must be allowed (fees not in exposure)."""
    cfg = make_config()
    cfg.trading.max_open_positions = 3
    cfg.trading.max_total_exposure_sol = 0.03
    cfg.trading.buy_amount_sol = 0.01
    positions = [
        make_position(position_id="1", mint="mint-a", entry_sol=0.01),
        make_position(position_id="2", mint="mint-b", entry_sol=0.01),
    ]
    assert can_open_position(positions, 0.01, cfg.trading, "mint-c") is None
    three = positions + [make_position(position_id="3", mint="mint-c", entry_sol=0.01)]
    assert current_exposure_sol(three) == pytest.approx(0.03)
