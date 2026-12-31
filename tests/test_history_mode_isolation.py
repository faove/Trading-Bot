"""Offline tests: dry_run vs live isolation and full-history P&L chart."""

from __future__ import annotations

from pathlib import Path

from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.history import TradeHistory, resolve_sqlite_path
from pumpfun_bot.models import ClosedTrade, Decision, Position
from tests.conftest import make_token


def _closed_trade(
    *,
    position_id: str,
    bot_id: str = "bot-1",
    pnl_sol: float,
    closed_at: str,
    dry_run: bool,
) -> ClosedTrade:
    return ClosedTrade(
        position_id=position_id,
        bot_id=bot_id,
        mint=f"mint-{position_id}",
        name="Token",
        symbol="TOK",
        entry_sol=0.01,
        exit_sol=0.01 + pnl_sol,
        token_amount=1000.0,
        pnl_sol=pnl_sol,
        pnl_pct=(pnl_sol / 0.01) * 100.0,
        exit_reason="take_profit",
        opened_at="2026-12-31T10:00:00+00:00",
        closed_at=closed_at,
        dry_run=dry_run,
        buy_signature="buy",
        sell_signature="sell",
    )


def _open_position(*, position_id: str, dry_run: bool, bot_id: str = "bot-1") -> Position:
    return Position(
        position_id=position_id,
        bot_id=bot_id,
        mint=f"mint-{position_id}",
        name="Open",
        symbol="OPN",
        creator="creator",
        entry_sol=0.02,
        token_amount=2000.0,
        entry_price_sol=0.00001,
        opened_at="2026-12-31T11:00:00+00:00",
        dry_run=dry_run,
        buy_signature="buy-open",
        status="open",
    )


def test_resolve_sqlite_path_prefers_mode_files(tmp_path: Path):
    configured = tmp_path / "trades.sqlite"
    dry_path = resolve_sqlite_path(configured, dry_run=True)
    live_path = resolve_sqlite_path(configured, dry_run=False)
    assert dry_path.name == "trades.dry_run.sqlite"
    assert live_path.name == "trades.live.sqlite"
    assert dry_path != live_path


def test_resolve_sqlite_path_keeps_legacy_shared_db(tmp_path: Path):
    configured = tmp_path / "trades.sqlite"
    configured.write_text("", encoding="utf-8")
    assert resolve_sqlite_path(configured, dry_run=True) == configured
    assert resolve_sqlite_path(configured, dry_run=False) == configured


def test_history_reads_are_scoped_by_dry_run(tmp_path: Path):
    history = TradeHistory(str(tmp_path / "shared.sqlite"))
    token = make_token()
    history.record_decision("bot-1", Decision("skip", "dry", token), dry_run=True)
    history.record_decision("bot-1", Decision("buy", "live", token), dry_run=False)

    dry_pos = _open_position(position_id="pos-dry", dry_run=True)
    live_pos = _open_position(position_id="pos-live", dry_run=False)
    history.upsert_position(dry_pos)
    history.upsert_position(live_pos)

    history.record_closed_trade(
        _closed_trade(
            position_id="closed-dry",
            pnl_sol=0.05,
            closed_at="2026-12-31T12:00:01+00:00",
            dry_run=True,
        )
    )
    history.record_closed_trade(
        _closed_trade(
            position_id="closed-live",
            pnl_sol=-0.02,
            closed_at="2026-12-31T12:00:02+00:00",
            dry_run=False,
        )
    )

    dry_open = history.load_open_positions("bot-1", dry_run=True)
    live_open = history.load_open_positions("bot-1", dry_run=False)
    assert [p.position_id for p in dry_open] == ["pos-dry"]
    assert [p.position_id for p in live_open] == ["pos-live"]

    dry_decisions = history.recent_decisions(dry_run=True, bot_id="bot-1")
    live_decisions = history.recent_decisions(dry_run=False, bot_id="bot-1")
    assert all(row["dry_run"] == 1 for row in dry_decisions)
    assert all(row["dry_run"] == 0 for row in live_decisions)
    assert dry_decisions[0]["reason"] == "dry"
    assert live_decisions[0]["reason"] == "live"

    dry_trades = history.recent_closed_trades(dry_run=True, bot_id="bot-1")
    live_trades = history.recent_closed_trades(dry_run=False, bot_id="bot-1")
    assert [row["position_id"] for row in dry_trades] == ["closed-dry"]
    assert [row["position_id"] for row in live_trades] == ["closed-live"]

    assert history.realized_pnl_sol("bot-1", dry_run=True) == 0.05
    assert history.realized_pnl_sol("bot-1", dry_run=False) == -0.02
    history.close()


def test_closing_trade_does_not_close_other_mode_position(tmp_path: Path):
    history = TradeHistory(str(tmp_path / "shared.sqlite"))
    # Same position_id collision scenario: never close the other mode's row.
    history.upsert_position(_open_position(position_id="same-id", dry_run=True))
    history.upsert_position(
        Position(
            position_id="same-id-live",
            bot_id="bot-1",
            mint="mint-live",
            name="Live",
            symbol="LIV",
            creator="creator",
            entry_sol=0.02,
            token_amount=2000.0,
            entry_price_sol=0.00001,
            opened_at="2026-12-31T11:00:00+00:00",
            dry_run=False,
            buy_signature="buy-live",
            status="open",
        )
    )
    history.record_closed_trade(
        _closed_trade(
            position_id="same-id",
            pnl_sol=0.01,
            closed_at="2026-12-31T12:30:00+00:00",
            dry_run=False,  # live close must not touch dry_run open row
        )
    )
    still_open = history.load_open_positions("bot-1", dry_run=True)
    assert [p.position_id for p in still_open] == ["same-id"]
    live_open = history.load_open_positions("bot-1", dry_run=False)
    assert [p.position_id for p in live_open] == ["same-id-live"]
    history.close()


def test_closed_pnl_series_matches_full_realized_total(tmp_path: Path):
    history = TradeHistory(str(tmp_path / "pnl.sqlite"))
    # More closed trades than the recent-window (80) so chart must not truncate.
    pnls = []
    for index in range(100):
        pnl = 0.001 if index % 2 == 0 else -0.0005
        pnls.append(pnl)
        history.record_closed_trade(
            _closed_trade(
                position_id=f"t-{index:03d}",
                pnl_sol=pnl,
                closed_at=f"2026-12-31T12:{index // 60:02d}:{index % 60:02d}+00:00",
                dry_run=True,
            )
        )
    # Noise in the other mode must not leak into the series.
    history.record_closed_trade(
        _closed_trade(
            position_id="live-noise",
            pnl_sol=9.99,
            closed_at="2026-12-31T13:00:00+00:00",
            dry_run=False,
        )
    )

    series = history.closed_pnl_series("bot-1", dry_run=True)
    recent = history.recent_closed_trades(limit=80, dry_run=True, bot_id="bot-1")
    assert len(series) == 100
    assert len(recent) == 80
    assert sum(row["pnl_sol"] for row in series) == sum(pnls)
    assert abs(
        sum(row["pnl_sol"] for row in series)
        - history.realized_pnl_sol("bot-1", dry_run=True)
    ) < 1e-12
    assert history.closed_trade_count("bot-1", dry_run=True) == 100
    assert history.closed_trade_count("bot-1", dry_run=False) == 1
    history.close()


def test_dashboard_pnl_chart_uses_full_history_not_recent_window():
    state = DashboardState()
    state.register_bot(
        {
            "id": "bot-1",
            "name": "Cazador",
            "strategy": "launch_sniper",
            "status": "en_ejecucion",
            "dry_run": True,
            "started_at": "2026-12-31T11:00:00+00:00",
            "realized_pnl_sol": 0.025,
            "unrealized_pnl_sol": 0.0,
            "closed_trades_total": 100,
        }
    )
    # Recent trades window is short; full pnl history is long and matches total.
    recent_only = [
        {"closed_at": f"2026-12-31T12:00:{i:02d}+00:00", "pnl_sol": 0.001}
        for i in range(5)
    ]
    full_history = [
        {"closed_at": f"2026-12-31T12:{i // 60:02d}:{i % 60:02d}+00:00", "pnl_sol": 0.00025}
        for i in range(100)
    ]
    state.load_trades(list(reversed(recent_only)))
    state.set_pnl_history(full_history, closed_count=100)

    snapshot = state.snapshot()
    assert snapshot["totals"]["realized_pnl_sol"] == 0.025
    assert snapshot["totals"]["closed_trades"] == 100
    assert snapshot["history_scope"]["mode_label"] == "simulación"
    assert snapshot["history_scope"]["totals_cover"] == "all_stored_history_current_mode"
    # Chart end value (realized) matches the full-history total, not the recent 5.
    realized_points = [
        point for point in snapshot["charts"]["pnl"] if point["unrealized_pnl_sol"] == 0.0
    ]
    assert realized_points
    assert abs(realized_points[-1]["value"] - 0.025) < 1e-12
    assert abs(snapshot["charts"]["pnl"][-1]["realized_pnl_sol"] - 0.025) < 1e-12
    # Recent trades list stays short for the table; chart is independent.
    assert len(snapshot["trades"]) == 5
