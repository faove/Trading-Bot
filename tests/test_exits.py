from datetime import datetime, timezone

import pytest

from pumpfun_bot.exits import evaluate_exit, pnl_pct, price_pnl_pct
from tests.conftest import make_config, make_position


NOW = datetime(2026, 12, 31, 12, 0, 30, tzinfo=timezone.utc)


def test_pnl_pct_basic():
    assert pnl_pct(0.01, 0.0125) == pytest.approx(25.0)
    assert pnl_pct(0.01, 0.0085) == pytest.approx(-15.0)
    assert pnl_pct(0.0, 1.0) == 0.0
    assert price_pnl_pct(0.00001, 0.0000125) == pytest.approx(25.0)


def test_take_profit_triggers():
    cfg = make_config()
    cfg.trading.stop_loss_confirmations = 1
    cfg.trading.min_hold_seconds = 0
    position = make_position()
    signal = evaluate_exit(position, 0.0125, NOW, cfg.trading)
    assert signal.should_exit is True
    assert signal.reason == "take_profit"


def test_stop_loss_triggers():
    cfg = make_config()
    cfg.trading.stop_loss_confirmations = 1
    cfg.trading.min_hold_seconds = 0
    position = make_position()
    signal = evaluate_exit(position, 0.0084, NOW, cfg.trading)
    assert signal.should_exit is True
    assert signal.reason == "stop_loss"


def test_stop_loss_needs_confirmations_on_price():
    cfg = make_config()
    cfg.trading.min_hold_seconds = 0
    cfg.trading.stop_loss_confirmations = 2
    position = make_position(entry_price_sol=0.00001)
    # First below-SL quote only increments streak; no exit yet.
    first = evaluate_exit(
        position,
        0.008,
        NOW,
        cfg.trading,
        current_price_sol=0.000008,
        sl_streak=0,
    )
    assert first.should_exit is False
    second = evaluate_exit(
        position,
        0.008,
        NOW,
        cfg.trading,
        current_price_sol=0.000008,
        sl_streak=1,
    )
    assert second.should_exit is True
    assert second.reason == "stop_loss"


def test_min_hold_blocks_stop_loss():
    cfg = make_config()
    cfg.trading.min_hold_seconds = 10.0
    cfg.trading.stop_loss_confirmations = 1
    position = make_position(opened_at="2026-12-31T12:00:25+00:00", entry_price_sol=0.00001)
    signal = evaluate_exit(
        position,
        0.008,
        NOW,
        cfg.trading,
        current_price_sol=0.000008,
        sl_streak=5,
    )
    assert signal.should_exit is False


def test_sl_uses_market_price_not_fee_laden_value():
    """Fees can make net value look -30% while spot is flat — SL must ignore that."""
    cfg = make_config()
    cfg.trading.min_hold_seconds = 0
    cfg.trading.stop_loss_confirmations = 1
    cfg.trading.stop_loss_pct = 15.0
    position = make_position(entry_sol=0.01, entry_price_sol=0.00001)
    # Fee-laden "value" looks like -30%, but market spot is unchanged.
    signal = evaluate_exit(
        position,
        0.007,
        NOW,
        cfg.trading,
        current_price_sol=0.00001,
        sl_streak=5,
    )
    assert signal.should_exit is False
    assert signal.pnl_pct == pytest.approx(0.0)


def test_max_hold_triggers():
    cfg = make_config()
    cfg.trading.min_hold_seconds = 0
    position = make_position(opened_at="2026-12-31T11:58:00+00:00")
    later = datetime(2026, 12, 31, 12, 0, 0, tzinfo=timezone.utc)
    signal = evaluate_exit(position, 0.0101, later, cfg.trading)
    assert signal.should_exit is True
    assert signal.reason == "tiempo_maximo"


def test_hold_when_inside_bands():
    cfg = make_config()
    cfg.trading.min_hold_seconds = 0
    position = make_position()
    signal = evaluate_exit(position, 0.0105, NOW, cfg.trading)
    assert signal.should_exit is False
    assert signal.reason == ""


def test_curve_complete_forces_exit():
    cfg = make_config()
    position = make_position()
    signal = evaluate_exit(position, 0.0101, NOW, cfg.trading, curve_complete=True)
    assert signal.should_exit is True
    assert signal.reason == "curva_completa"


def test_max_hold_frees_even_when_in_profit():
    """Expired positions free exposure via tiempo_maximo even if TP would also fire."""
    cfg = make_config()
    cfg.trading.min_hold_seconds = 0
    position = make_position(opened_at="2026-12-31T11:00:00+00:00")
    signal = evaluate_exit(position, 0.02, NOW, cfg.trading)
    assert signal.reason == "tiempo_maximo"


def test_take_profit_when_not_expired():
    cfg = make_config()
    cfg.trading.min_hold_seconds = 0
    cfg.trading.max_hold_seconds = 600.0
    position = make_position(opened_at="2026-12-31T12:00:00+00:00")
    signal = evaluate_exit(position, 0.02, NOW, cfg.trading)
    assert signal.reason == "take_profit"
