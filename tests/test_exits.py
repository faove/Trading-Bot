from datetime import datetime, timezone

import pytest

from pumpfun_bot.exits import evaluate_exit, pnl_pct
from tests.conftest import make_config, make_position


NOW = datetime(2026, 12, 31, 12, 0, 30, tzinfo=timezone.utc)


def test_pnl_pct_basic():
    assert pnl_pct(0.01, 0.0125) == pytest.approx(25.0)
    assert pnl_pct(0.01, 0.0085) == pytest.approx(-15.0)
    assert pnl_pct(0.0, 1.0) == 0.0


def test_take_profit_triggers():
    cfg = make_config()
    position = make_position()
    signal = evaluate_exit(position, 0.0125, NOW, cfg.trading)
    assert signal.should_exit is True
    assert signal.reason == "take_profit"


def test_stop_loss_triggers():
    cfg = make_config()
    position = make_position()
    signal = evaluate_exit(position, 0.0084, NOW, cfg.trading)
    assert signal.should_exit is True
    assert signal.reason == "stop_loss"


def test_max_hold_triggers():
    cfg = make_config()
    position = make_position(opened_at="2026-12-31T11:58:00+00:00")
    later = datetime(2026, 12, 31, 12, 0, 0, tzinfo=timezone.utc)
    signal = evaluate_exit(position, 0.0101, later, cfg.trading)
    assert signal.should_exit is True
    assert signal.reason == "tiempo_maximo"


def test_hold_when_inside_bands():
    cfg = make_config()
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


def test_take_profit_has_priority_over_time_when_both_true():
    cfg = make_config()
    position = make_position(opened_at="2026-12-31T11:00:00+00:00")
    signal = evaluate_exit(position, 0.02, NOW, cfg.trading)
    assert signal.reason == "take_profit"
