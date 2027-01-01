"""Regression tests for the four post-PR#6 monitor bugs."""

from __future__ import annotations

import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path

from solders.pubkey import Pubkey

from pumpfun_bot.config import FeeConfig, PricingConfig, TradingConfig
from pumpfun_bot.curve import SYSTEM_PROGRAM_ID, quote_from_ui_reserves
from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.engine import TradingEngine
from pumpfun_bot.execution.dry_run import DryRunExecutor
from pumpfun_bot.fees import simulate_buy_with_fees
from pumpfun_bot.history import TradeHistory
from pumpfun_bot.models import CurveQuote, NewToken, Position, iso_now
from pumpfun_bot.pricing import CurvePricer
from tests.conftest import make_config, make_position, make_token


def _curve_bytes(
    *,
    virtual_sol_lamports: int,
    virtual_token_raw: int = 1_073_000_000_000_000,
    quote_mint: str = SYSTEM_PROGRAM_ID,
    mayhem: bool = False,
) -> bytes:
    data = bytearray(206)
    data[0:8] = bytes([23, 183, 248, 55, 96, 216, 172, 96])
    struct.pack_into(
        "<QQQQQ",
        data,
        8,
        virtual_token_raw,
        virtual_sol_lamports,
        793_100_000_000_000,
        0,
        1_000_000_000_000_000,
    )
    data[48] = 0
    creator = Pubkey.from_string("JiNMAUC4ZKknmkz4GSvF4PS2N7MHvgym8hqccPmfVfD")
    data[49:81] = bytes(creator)
    data[81] = int(mayhem)
    data[82] = 0
    data[83:115] = bytes(Pubkey.from_string(quote_mint))
    return bytes(data)


class DictRpc:
    def __init__(self, accounts: dict[str, bytes | None]) -> None:
        self.accounts = accounts

    async def get_account_base64(self, address: str) -> bytes | None:
        if address in self.accounts:
            return self.accounts[address]
        return None


async def test_pricer_rejects_non_sol_onchain_without_ws_fallback():
    """Bug 1+4: non-SOL on-chain curve must NOT fall back to WS default reserves."""
    from pumpfun_bot.curve import bonding_curve_pda

    mint = "izGKukCqVMBUgdRWtSt5df6TayQqpUDDhZb8S7Y48e5"
    curve = bonding_curve_pda(mint)
    raw = _curve_bytes(
        virtual_sol_lamports=30_000_000_000,
        quote_mint="pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn",
    )
    pricer = CurvePricer(DictRpc({curve: raw}), pricing=PricingConfig(), fetch_attempts=1)
    token = make_token(
        mint=mint,
        bonding_curve=curve,
        virtual_sol_reserves=30.0,
        virtual_token_reserves=1_073_000_000.0,
    )
    quote = await pricer.quote_token(token)
    assert quote is None


async def test_pricer_missing_account_does_not_use_ws_reserves():
    from pumpfun_bot.curve import bonding_curve_pda

    mint = "Bxe8FPmTrveACNN1awD8PtEzEEvcvTsGedxY9EN4Ubpe"
    curve = bonding_curve_pda(mint)
    pricer = CurvePricer(DictRpc({}), pricing=PricingConfig(), fetch_attempts=1)
    token = make_token(
        mint=mint,
        bonding_curve=curve,
        virtual_sol_reserves=30.0,
        virtual_token_reserves=1_073_000_000.0,
    )
    assert await pricer.quote_token(token) is None


async def test_pricer_uses_distinct_onchain_reserves_per_mint():
    """Bug 4: each mint must price from its own on-chain reserves."""
    from pumpfun_bot.curve import bonding_curve_pda

    mint_a = "Bxe8FPmTrveACNN1awD8PtEzEEvcvTsGedxY9EN4Ubpe"
    mint_b = "dk4yRRPNL8oUYRJHb5joGGcW2X488Jx8GuVx6A8z6in"
    curve_a = bonding_curve_pda(mint_a)
    curve_b = bonding_curve_pda(mint_b)
    raw_a = _curve_bytes(virtual_sol_lamports=30_000_000_000, virtual_token_raw=1_073_000_000_000_000)
    raw_b = _curve_bytes(virtual_sol_lamports=45_000_000_000, virtual_token_raw=900_000_000_000_000)
    pricer = CurvePricer(
        DictRpc({curve_a: raw_a, curve_b: raw_b}),
        pricing=PricingConfig(),
        fetch_attempts=1,
    )
    qa = await pricer.quote_token(make_token(mint=mint_a, bonding_curve=curve_a))
    qb = await pricer.quote_token(make_token(mint=mint_b, bonding_curve=curve_b))
    assert qa is not None and qb is not None
    assert qa.virtual_sol_reserves != qb.virtual_sol_reserves
    assert qa.price_sol != qb.price_sol

    trading = TradingConfig(slippage_pct=15.0)
    fees = FeeConfig()
    tokens_a, _, _, _ = simulate_buy_with_fees(qa, 0.01, fees=fees, trading=trading)
    tokens_b, _, _, _ = simulate_buy_with_fees(qb, 0.01, fees=fees, trading=trading)
    assert tokens_a != tokens_b
    # Historic bug charged trading.slippage_pct=15% as a fill cost → ~301029 tokens.
    # With extra_slippage_pct=1 the fill stays near the raw curve output.
    default_tokens, _, _, _ = simulate_buy_with_fees(
        quote_from_ui_reserves("d", 30.0, 1_073_000_000.0),
        0.01,
        fees=fees,
        trading=trading,
    )
    assert abs(default_tokens - 301029.118553) > 1000


async def test_dry_run_buy_requires_trusted_quote():
    executor = DryRunExecutor()
    try:
        await executor.buy(make_token(), 0.01, None)
        assert False, "expected RuntimeError"
    except RuntimeError as exc:
        assert "confiable" in str(exc).lower() or "cotización" in str(exc).lower()


async def test_dry_run_buy_amount_is_principal_not_spent():
    quote = quote_from_ui_reserves("m", 30.0, 1_073_000_000.0)
    fill = await DryRunExecutor().buy(make_token(mint="m"), 0.01, quote)
    assert fill.amount_sol == 0.01
    assert fill.fee_sol > 0


class SelectivePricer:
    """Return trusted quotes only for allowlisted mints."""

    def __init__(self, trusted: dict[str, CurveQuote], untrusted: dict[str, CurveQuote] | None = None):
        self.trusted = trusted
        self.untrusted = untrusted or {}

    async def quote_token(self, token: NewToken) -> CurveQuote | None:
        if token.mint in self.trusted:
            return self.trusted[token.mint]
        if token.mint in self.untrusted:
            return self.untrusted[token.mint]
        return None

    async def quote_mint(self, mint: str, curve_address: str | None = None) -> CurveQuote | None:
        if mint in self.trusted:
            return self.trusted[mint]
        if mint in self.untrusted:
            return self.untrusted[mint]
        return None


async def test_engine_skips_buy_without_trusted_sol_quote(tmp_path: Path):
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.history.sqlite_path = str(tmp_path / "trades.sqlite")
    cfg.filters.min_market_cap_sol = 0.0
    cfg.filters.max_market_cap_sol = 0.0
    cfg.filters.min_virtual_sol_reserves = 0.0
    cfg.filters.max_initial_buy_sol = 0.0

    bad_mint = "izGKukCqVMBUgdRWtSt5df6TayQqpUDDhZb8S7Y48e5"
    bad = quote_from_ui_reserves(bad_mint, 30.0, 1_073_000_000.0)
    bad.is_sol_quote = False
    bad.pricing_trusted = False
    bad.reject_reason = "quote_mint no es SOL"

    history = TradeHistory(cfg.history.sqlite_path)
    engine = TradingEngine(
        cfg,
        history=history,
        pricer=SelectivePricer({}, untrusted={bad_mint: bad}),
        executor=DryRunExecutor(),
    )
    await engine._setup_runtime()
    token = make_token(mint=bad_mint, name="BtcGram", symbol="BTCG", bonding_curve="")
    await engine.handle_token(token)
    assert engine.positions == {}
    feed = history.recent_decisions(limit=20, dry_run=True)
    # Decision may still be buy from strategy; open path must skip.
    assert not history.load_open_positions(cfg.bot.id, dry_run=True)
    history.close()


async def test_engine_force_closes_unquoted_after_max_hold(tmp_path: Path):
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.trading.max_hold_seconds = 90.0
    cfg.trading.min_hold_seconds = 0
    cfg.history.sqlite_path = str(tmp_path / "trades.sqlite")

    opened = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    position = make_position(
        position_id="stuck1",
        mint="stuckmint",
        opened_at=opened,
        entry_sol=0.01,
        current_value_sol=0.0,
        dry_run=True,
    )
    history = TradeHistory(cfg.history.sqlite_path)
    history.upsert_position(position)

    engine = TradingEngine(
        cfg,
        history=history,
        pricer=SelectivePricer({}),  # always None → unquotable
        executor=DryRunExecutor(),
    )
    await engine._setup_runtime()
    engine.positions[position.position_id] = position
    await engine._mark_and_exit()

    assert position.position_id not in engine.positions
    trades = history.recent_closed_trades(limit=10, dry_run=True)
    assert trades
    assert trades[0]["exit_reason"] == "sin_cotizacion"
    assert float(trades[0]["exit_sol"]) == 0.0
    history.close()


async def test_engine_startup_sweeps_expired_unquotable(tmp_path: Path):
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.trading.max_hold_seconds = 90.0
    cfg.history.sqlite_path = str(tmp_path / "trades.sqlite")

    opened = (datetime.now(timezone.utc) - timedelta(seconds=200)).isoformat()
    position = make_position(
        position_id="boot-stuck",
        mint="bootmint",
        opened_at=opened,
        entry_sol=0.01,
        current_value_sol=0.004,
        dry_run=True,
    )
    history = TradeHistory(cfg.history.sqlite_path)
    history.upsert_position(position)

    engine = TradingEngine(
        cfg,
        state=DashboardState(),
        history=history,
        pricer=SelectivePricer({}),
        executor=DryRunExecutor(),
    )
    await engine._setup_runtime()
    engine._restore_positions()
    assert "boot-stuck" in engine.positions
    # DB does not persist MTM; last trusted in-memory value is used when present.
    engine.positions["boot-stuck"].last_trusted_value_sol = 0.004
    await engine._sweep_stuck_positions_on_startup()
    assert "boot-stuck" not in engine.positions
    trades = history.recent_closed_trades(limit=5, dry_run=True)
    assert trades[0]["exit_reason"] == "sin_cotizacion"
    assert float(trades[0]["exit_sol"]) == 0.004
    history.close()


async def test_engine_entry_uses_spot_and_principal(tmp_path: Path):
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.history.sqlite_path = str(tmp_path / "trades.sqlite")
    cfg.filters.min_market_cap_sol = 0.0
    cfg.filters.max_market_cap_sol = 0.0
    cfg.filters.min_virtual_sol_reserves = 0.0
    cfg.filters.max_initial_buy_sol = 0.0

    good_mint = "Bxe8FPmTrveACNN1awD8PtEzEEvcvTsGedxY9EN4Ubpe"
    quote = quote_from_ui_reserves(good_mint, 42.0, 900_000_000.0)
    history = TradeHistory(cfg.history.sqlite_path)
    engine = TradingEngine(
        cfg,
        history=history,
        pricer=SelectivePricer({good_mint: quote}),
        executor=DryRunExecutor(trading=cfg.trading, fees=cfg.fees),
    )
    await engine._setup_runtime()
    token = make_token(
        mint=good_mint,
        bonding_curve="",
        virtual_sol_reserves=42.0,
        virtual_token_reserves=900_000_000.0,
    )
    await engine._open_position(token, 0.01)
    assert len(engine.positions) == 1
    pos = next(iter(engine.positions.values()))
    assert pos.entry_sol == 0.01
    assert pos.entry_price_sol == quote.price_sol
    history.close()


async def test_stop_loss_ignores_fee_drag_right_after_entry(tmp_path: Path):
    """Bug 3: flat market must not SL from fee/slippage MTM."""
    cfg = make_config()
    cfg.dry_run = True
    cfg.dashboard.enabled = False
    cfg.trading.min_hold_seconds = 0
    cfg.trading.stop_loss_confirmations = 1
    cfg.trading.stop_loss_pct = 15.0
    cfg.trading.take_profit_pct = 80.0
    cfg.trading.max_hold_seconds = 600.0
    cfg.history.sqlite_path = str(tmp_path / "trades.sqlite")

    quote = quote_from_ui_reserves("flat", 30.0, 1_073_000_000.0)
    opened = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    position = make_position(
        position_id="flat1",
        mint="flat",
        entry_sol=0.01,
        entry_price_sol=quote.price_sol,
        token_amount=301029.118553,
        opened_at=opened,
        dry_run=True,
    )
    history = TradeHistory(cfg.history.sqlite_path)
    engine = TradingEngine(
        cfg,
        history=history,
        pricer=SelectivePricer({"flat": quote}),
        executor=DryRunExecutor(trading=cfg.trading, fees=cfg.fees),
    )
    await engine._setup_runtime()
    engine.positions[position.position_id] = position
    await engine._mark_and_exit()
    assert position.position_id in engine.positions
    assert abs(position.unrealized_pnl_pct) < 1.0
    history.close()
