from datetime import datetime, timedelta, timezone
from pathlib import Path

from pumpfun_bot.curve import quote_from_ui_reserves
from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.engine import TradingEngine
from pumpfun_bot.execution.dry_run import DryRunExecutor
from pumpfun_bot.history import TradeHistory
from pumpfun_bot.models import CurveQuote
from pumpfun_bot.sol_usdt import SolUsdtQuote
from pumpfun_bot.sources.replay import ReplaySource
from tests.conftest import make_config


class FakePricer:
    def __init__(self) -> None:
        self.multiplier = 1.0

    async def quote_token(self, token) -> CurveQuote:
        return quote_from_ui_reserves(
            token.mint,
            token.virtual_sol_reserves * self.multiplier,
            token.virtual_token_reserves,
        )

    async def quote_mint(self, mint: str, curve_address: str | None = None) -> CurveQuote:
        # Lift virtual SOL so open positions can hit take-profit in this offline test.
        return quote_from_ui_reserves(mint, 30.0 * self.multiplier, 1_073_000_000.0)


async def test_engine_replay_dry_run_opens_and_closes(tmp_path: Path):
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.history.sqlite_path = str(tmp_path / "trades.sqlite")
    cfg.trading.max_hold_seconds = 0.2
    cfg.trading.poll_interval_seconds = 0.05
    cfg.trading.take_profit_pct = 500.0
    cfg.trading.stop_loss_pct = 90.0
    cfg.filters.min_market_cap_sol = 0.0
    cfg.filters.max_market_cap_sol = 0.0
    cfg.filters.min_virtual_sol_reserves = 0.0
    cfg.filters.max_initial_buy_sol = 0.0
    cfg.source.kind = "replay"
    cfg.source.replay_path = "data/sample_new_tokens.jsonl"
    cfg.source.replay_delay_seconds = 0.0

    history = TradeHistory(cfg.history.sqlite_path)
    engine = TradingEngine(
        cfg,
        history=history,
        pricer=FakePricer(),
        executor=DryRunExecutor(),
        source=ReplaySource(cfg.source.replay_path, delay_seconds=0.0),
    )
    await engine.run(duration_seconds=1.2)

    decisions = history.recent_decisions(limit=50, dry_run=True)
    trades = history.recent_closed_trades(limit=50, dry_run=True)
    assert decisions
    assert any(row["action"] == "buy" for row in decisions)
    assert trades
    assert all(trade["dry_run"] == 1 for trade in trades)
    history.close()


async def test_engine_respects_max_positions_during_replay(tmp_path: Path):
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.trading.max_open_positions = 1
    cfg.trading.max_total_exposure_sol = 1.0
    cfg.trading.max_hold_seconds = 60.0
    cfg.trading.poll_interval_seconds = 5.0
    cfg.filters.min_market_cap_sol = 0.0
    cfg.filters.max_market_cap_sol = 0.0
    cfg.filters.min_virtual_sol_reserves = 0.0
    cfg.filters.max_initial_buy_sol = 0.0
    history = TradeHistory(str(tmp_path / "trades.sqlite"))
    engine = TradingEngine(
        cfg,
        history=history,
        pricer=FakePricer(),
        executor=DryRunExecutor(),
        source=ReplaySource("data/sample_new_tokens.jsonl", delay_seconds=0.0),
    )
    await engine.run(duration_seconds=0.8)
    buys = [
        row
        for row in history.recent_decisions(limit=50, dry_run=True)
        if row["action"] == "buy"
    ]
    skips = [
        row
        for row in history.recent_decisions(limit=50, dry_run=True)
        if row["action"] == "skip"
    ]
    assert len(buys) == 1
    assert any("máximo de posiciones" in (row["reason"] or "") for row in skips)
    history.close()


class FakeSolPriceFeed:
    def __init__(self, usdt: float = 200.0) -> None:
        self.usdt = usdt
        self.refresh_calls = 0

    async def refresh(self) -> SolUsdtQuote:
        self.refresh_calls += 1
        return SolUsdtQuote(
            usdt=self.usdt,
            available=True,
            source="mock",
            updated_at="2026-12-31T12:00:00+00:00",
        )

    async def close(self) -> None:
        return None


async def test_engine_replay_updates_sol_usdt_on_dashboard(tmp_path: Path):
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.dashboard.sol_price_refresh_seconds = 60
    cfg.history.sqlite_path = str(tmp_path / "trades.sqlite")
    cfg.filters.min_market_cap_sol = 0.0
    cfg.filters.max_market_cap_sol = 0.0
    cfg.filters.min_virtual_sol_reserves = 0.0
    cfg.filters.max_initial_buy_sol = 0.0
    cfg.trading.max_hold_seconds = 60.0
    cfg.trading.poll_interval_seconds = 5.0

    state = DashboardState()
    feed = FakeSolPriceFeed(usdt=175.5)
    history = TradeHistory(cfg.history.sqlite_path)
    engine = TradingEngine(
        cfg,
        state=state,
        history=history,
        pricer=FakePricer(),
        executor=DryRunExecutor(),
        source=ReplaySource("data/sample_new_tokens.jsonl", delay_seconds=0.0),
        sol_price_feed=feed,
    )
    await engine.run(duration_seconds=0.5)
    snapshot = state.snapshot()
    assert feed.refresh_calls >= 1
    assert snapshot["sol_price"]["available"] is True
    assert snapshot["sol_price"]["usdt"] == 175.5
    assert snapshot["sol_price"]["source"] == "mock"
    assert snapshot["charts"]["pnl"]
    history.close()


async def test_engine_replay_records_position_price_chart(tmp_path: Path):
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.history.sqlite_path = str(tmp_path / "trades.sqlite")
    cfg.filters.min_market_cap_sol = 0.0
    cfg.filters.max_market_cap_sol = 0.0
    cfg.filters.min_virtual_sol_reserves = 0.0
    cfg.filters.max_initial_buy_sol = 0.0
    cfg.trading.max_hold_seconds = 60.0
    cfg.trading.poll_interval_seconds = 0.1
    cfg.trading.take_profit_pct = 500.0
    cfg.trading.stop_loss_pct = 90.0

    state = DashboardState()
    history = TradeHistory(cfg.history.sqlite_path)
    engine = TradingEngine(
        cfg,
        state=state,
        history=history,
        pricer=FakePricer(),
        executor=DryRunExecutor(),
        source=ReplaySource("data/sample_new_tokens.jsonl", delay_seconds=0.0),
        sol_price_feed=FakeSolPriceFeed(),
    )
    await engine.run(duration_seconds=0.6)
    snapshot = state.snapshot()
    assert snapshot["positions"]
    position_id = snapshot["positions"][0]["position_id"]
    chart = snapshot["charts"]["prices"][position_id]
    assert chart["line"]
    assert chart["entry_price_sol"] > 0
    assert chart["take_profit_price_sol"] > chart["entry_price_sol"]
    assert chart["stop_loss_price_sol"] < chart["entry_price_sol"]
    history.close()
