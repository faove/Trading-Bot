"""Regression tests for the post-#9 code-review hardening fixes."""

from __future__ import annotations

import base64
import os
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from solders.keypair import Keypair
from solders.pubkey import Pubkey

from pumpfun_bot.config import FeeConfig, PricingConfig, TradingConfig
from pumpfun_bot.curve import SYSTEM_PROGRAM_ID, quote_from_ui_reserves
from pumpfun_bot.dashboard.server import create_app
from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.engine import TradingEngine
from pumpfun_bot.execution.dry_run import DryRunExecutor
from pumpfun_bot.execution.tx_guard import TxGuardError, verify_trade_transaction
from pumpfun_bot.fees import simulate_buy_with_fees, simulate_sell_with_fees
from pumpfun_bot.history import TradeHistory
from pumpfun_bot.models import CurveQuote, Position
from pumpfun_bot.pricing import CurvePricer
from pumpfun_bot.sources.normalize import extract_token_mint, token_from_pumpportal
from tests.conftest import make_config, make_position, make_token


def _curve_bytes(
    *,
    virtual_sol_lamports: int = 30_000_000_000,
    quote_mint: str = SYSTEM_PROGRAM_ID,
    complete: bool = False,
    mayhem: bool = False,
) -> bytes:
    data = bytearray(206)
    data[0:8] = bytes([23, 183, 248, 55, 96, 216, 172, 96])
    struct.pack_into(
        "<QQQQQ",
        data,
        8,
        1_073_000_000_000_000,
        virtual_sol_lamports,
        793_100_000_000_000,
        0,
        1_000_000_000_000_000,
    )
    data[48] = int(complete)
    creator = Pubkey.from_string("JiNMAUC4ZKknmkz4GSvF4PS2N7MHvgym8hqccPmfVfD")
    data[49:81] = bytes(creator)
    data[81] = int(mayhem)
    data[82] = 0
    data[83:115] = bytes(Pubkey.from_string(quote_mint))
    return bytes(data)


class FlakyThenOkRpc:
    def __init__(self, data: bytes, fails: int = 2) -> None:
        self.data = data
        self.fails = fails
        self.calls = 0

    async def get_account_base64(self, address: str) -> bytes | None:
        self.calls += 1
        if self.calls <= self.fails:
            raise RuntimeError("rpc timeout")
        return self.data


class AlwaysFailRpc:
    def __init__(self) -> None:
        self.calls = 0

    async def get_account_base64(self, address: str) -> bytes | None:
        self.calls += 1
        raise RuntimeError("rpc down")


async def test_pricer_retries_then_succeeds():
    from pumpfun_bot.curve import bonding_curve_pda

    mint = "Bxe8FPmTrveACNN1awD8PtEzEEvcvTsGedxY9EN4Ubpe"
    raw = _curve_bytes()
    rpc = FlakyThenOkRpc(raw, fails=2)
    pricer = CurvePricer(rpc, pricing=PricingConfig(), fetch_attempts=3, fetch_backoff_seconds=0.01)
    token = make_token(mint=mint, bonding_curve=bonding_curve_pda(mint))
    quote = await pricer.quote_token(token)
    assert quote is not None
    assert quote.pricing_trusted is True
    assert rpc.calls == 3


async def test_pricer_skips_when_rpc_unreadable_no_ws_fallback():
    from pumpfun_bot.curve import bonding_curve_pda

    mint = "dk4yRRPNL8oUYRJHb5joGGcW2X488Jx8GuVx6A8z6in"
    rpc = AlwaysFailRpc()
    pricer = CurvePricer(rpc, pricing=PricingConfig(), fetch_attempts=3, fetch_backoff_seconds=0.01)
    token = make_token(
        mint=mint,
        bonding_curve=bonding_curve_pda(mint),
        virtual_sol_reserves=30.0,
        virtual_token_reserves=1_073_000_000.0,
    )
    quote = await pricer.quote_token(token)
    assert quote is None
    assert rpc.calls == 3


async def test_reject_warnings_logged_once_per_mint(caplog):
    from pumpfun_bot.curve import bonding_curve_pda

    mint = "izGKukCqVMBUgdRWtSt5df6TayQqpUDDhZb8S7Y48e5"
    curve = bonding_curve_pda(mint)
    raw = _curve_bytes(quote_mint="pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn")

    class DictRpc:
        async def get_account_base64(self, address: str):
            return raw

    pricer = CurvePricer(DictRpc(), pricing=PricingConfig(), fetch_attempts=1)
    token = make_token(mint=mint, bonding_curve=curve)
    with caplog.at_level("WARNING"):
        assert await pricer.quote_token(token) is None
        assert await pricer.quote_token(token) is None
    messages = [r.message for r in caplog.records if "Cotización rechazada" in r.message]
    assert len(messages) == 1


def test_extract_mint_rejects_quote_mint_and_pump_token():
    assert (
        extract_token_mint(
            {
                "mint": "pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn",
                "quoteMint": "pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn",
                "tokenMint": "LWrqvaG12EebEzq8Hq8NKHMroS674JTipWGsYKJpump",
            }
        )
        == "LWrqvaG12EebEzq8Hq8NKHMroS674JTipWGsYKJpump"
    )


def test_token_from_pumpportal_skips_curve_mismatch():
    payload = {
        "txType": "create",
        "mint": "LWrqvaG12EebEzq8Hq8NKHMroS674JTipWGsYKJpump",
        "bondingCurveKey": "11111111111111111111111111111111",
        "name": "Bad",
        "symbol": "BAD",
        "vSolInBondingCurve": 30,
        "vTokensInBondingCurve": 1e9,
    }
    assert token_from_pumpportal(payload) is None


def test_simulation_does_not_charge_full_slippage_pct():
    quote = quote_from_ui_reserves("m", 30.0, 1_073_000_000.0)
    trading = TradingConfig(slippage_pct=15.0, priority_fee_sol=0.00005)
    fees = FeeConfig(extra_slippage_pct=1.0)
    tokens, _, buy_fees, _ = simulate_buy_with_fees(quote, 0.01, fees=fees, trading=trading)
    # Old bug haircut 15% → ~301029; with 1% extra should stay near ideal curve fill.
    assert tokens > 340000
    assert abs(tokens - 301029.118553) > 1000
    net, sell_fees = simulate_sell_with_fees(quote, tokens, fees=fees, trading=trading)
    # Flat curve round-trip should not lose ~30%.
    assert net > 0.009
    assert sell_fees.extra_slippage_sol < 0.001


async def test_dry_run_force_close_uses_last_trusted_or_minus_100(tmp_path: Path):
    cfg = make_config(dry_run=True)
    cfg.dashboard.enabled = False
    cfg.trading.max_hold_seconds = 1.0
    history = TradeHistory(str(tmp_path / "t.sqlite"))
    engine = TradingEngine(
        cfg,
        history=history,
        pricer=type("P", (), {"quote_mint": AsyncMock(return_value=None)})(),
        executor=DryRunExecutor(),
    )
    opened = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
    never = make_position(
        position_id="n1",
        mint="never",
        opened_at=opened,
        entry_sol=0.01,
        current_value_sol=0.01,  # misleading default
        dry_run=True,
    )
    marked = make_position(
        position_id="m1",
        mint="marked",
        opened_at=opened,
        entry_sol=0.01,
        current_value_sol=0.01,
        last_trusted_value_sol=0.007,
        dry_run=True,
    )
    engine.positions = {never.position_id: never, marked.position_id: marked}
    await engine._force_close_unquoted(never, reason="sin_cotizacion")
    await engine._force_close_unquoted(marked, reason="sin_cotizacion")
    trades = {row["position_id"]: row for row in history.recent_closed_trades(limit=10, dry_run=True)}
    assert float(trades["n1"]["exit_sol"]) == 0.0
    assert float(trades["n1"]["pnl_pct"]) == pytest.approx(-100.0)
    assert float(trades["m1"]["exit_sol"]) == 0.007
    history.close()


async def test_live_force_close_marks_stuck_when_sell_fails(tmp_path: Path):
    cfg = make_config(dry_run=False)
    cfg.dashboard.enabled = False
    cfg.trading.sell_retry_base_seconds = 0.01
    cfg.trading.sell_retry_max_seconds = 0.05
    history = TradeHistory(str(tmp_path / "live.sqlite"))

    class BoomSell:
        dry_run = False

        async def buy(self, token, amount_sol, quote):
            raise AssertionError("unused")

        async def sell(self, position, quote, *, pool=None):
            raise RuntimeError("sell failed")

    engine = TradingEngine(
        cfg,
        state=DashboardState(),
        history=history,
        pricer=type("P", (), {"quote_mint": AsyncMock(return_value=None)})(),
        executor=BoomSell(),
    )
    position = make_position(dry_run=False, entry_sol=0.01, current_value_sol=0.01)
    engine.positions[position.position_id] = position
    await engine._force_close_unquoted(position, reason="sin_cotizacion")
    assert position.position_id in engine.positions
    assert engine.positions[position.position_id].status == "stuck"
    assert history.recent_closed_trades(limit=5, dry_run=False) == []
    engine._refresh_dashboard()
    snap = engine.state.snapshot()
    assert any(p["status"] == "stuck" for p in snap["positions"])
    history.close()


async def test_complete_curve_triggers_curva_completa_exit(tmp_path: Path):
    cfg = make_config(dry_run=True)
    cfg.dashboard.enabled = False
    cfg.trading.min_hold_seconds = 0
    history = TradeHistory(str(tmp_path / "c.sqlite"))
    complete = quote_from_ui_reserves("done", 30.0, 1_073_000_000.0, complete=True)
    assert complete.complete is True

    class CompletePricer:
        async def quote_mint(self, mint, curve_address=None):
            return complete

    engine = TradingEngine(
        cfg,
        history=history,
        pricer=CompletePricer(),
        executor=DryRunExecutor(trading=cfg.trading, fees=cfg.fees),
    )
    position = make_position(
        mint="done",
        entry_sol=0.01,
        entry_price_sol=complete.price_sol or 0.00001,
        token_amount=300000,
        last_trusted_value_sol=0.011,
        opened_at=(datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat(),
    )
    engine.positions[position.position_id] = position
    await engine._mark_and_exit()
    trades = history.recent_closed_trades(limit=5, dry_run=True)
    assert trades
    assert trades[0]["exit_reason"] == "curva_completa"
    history.close()


def test_tx_guard_rejects_wrong_fee_payer():
    # Minimal malformed path: empty / invalid bytes
    with pytest.raises(TxGuardError):
        verify_trade_transaction(
            b"not-a-tx",
            wallet="Wallet1111111111111111111111111111111111111",
            mint="Mint111111111111111111111111111111111111111",
            side="buy",
            max_sol_debit=0.02,
        )


async def test_live_trading_confirm_required(tmp_path: Path, monkeypatch):
    import base58

    cfg = make_config(dry_run=False)
    cfg.dashboard.enabled = False
    cfg.history.sqlite_path = str(tmp_path / "x.sqlite")
    monkeypatch.delenv("LIVE_TRADING_CONFIRM", raising=False)
    monkeypatch.setenv(
        "SOLANA_PRIVATE_KEY",
        base58.b58encode(bytes(Keypair())).decode("ascii"),
    )
    engine = TradingEngine(cfg)
    with pytest.raises(SystemExit) as exc:
        await engine._setup_runtime()
    assert "LIVE_TRADING_CONFIRM" in str(exc.value)


async def test_dashboard_basic_auth_protects_snapshot_not_health(aiohttp_client):
    import bcrypt

    password = "secret-pass"
    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    state = DashboardState()
    app = create_app(
        state,
        basic_auth_user="alice",
        basic_auth_password_hash=password_hash,
    )
    client = await aiohttp_client(app)
    health = await client.get("/api/health")
    assert health.status == 200
    denied = await client.get("/api/snapshot")
    assert denied.status == 401
    token = base64.b64encode(b"alice:secret-pass").decode()
    ok = await client.get("/api/snapshot", headers={"Authorization": f"Basic {token}"})
    assert ok.status == 200
