"""Offline tests for non-SOL quote rejection, fees, and history recompute."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from solders.pubkey import Pubkey

from pumpfun_bot.config import FeeConfig, TradingConfig
from pumpfun_bot.curve import (
    SYSTEM_PROGRAM_ID,
    decode_curve_account,
    quote_from_ui_reserves,
    simulate_buy_tokens,
    simulate_sell_sol,
    validate_sol_curve_quote,
)
from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.execution.dry_run import DryRunExecutor
from pumpfun_bot.fees import simulate_buy_with_fees, simulate_sell_with_fees
from pumpfun_bot.history import TradeHistory
from pumpfun_bot.models import ClosedTrade, Position
from pumpfun_bot.recompute_history import classify_outlier, recompute_history
from tests.conftest import make_token


def _curve_bytes(
    *,
    virtual_sol_lamports: int,
    quote_mint: str = SYSTEM_PROGRAM_ID,
    mayhem: bool = False,
    complete: bool = False,
) -> bytes:
    data = bytearray(206)
    data[0:8] = bytes([23, 183, 248, 55, 96, 216, 172, 96])
    struct.pack_into(
        "<QQQQQ",
        data,
        8,
        1_073_000_000_000_000,  # virtual tokens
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


def test_decode_rejects_non_sol_quote_mint():
    raw = _curve_bytes(
        virtual_sol_lamports=924_827_549_275,
        quote_mint="pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn",
    )
    quote = decode_curve_account(raw, "mint")
    assert quote.is_sol_quote is False
    assert quote.pricing_trusted is False
    assert "quote_mint" in quote.reject_reason


def test_decode_rejects_mayhem_even_if_sol_quote():
    raw = _curve_bytes(virtual_sol_lamports=30_000_000_000, mayhem=True)
    quote = decode_curve_account(raw, "mint")
    assert quote.is_mayhem_mode is True
    assert quote.pricing_trusted is False


def test_validate_rejects_impossible_virtual_sol_and_jumps():
    good = quote_from_ui_reserves("m", 30.0, 1_073_000_000.0)
    assert good.pricing_trusted is True
    bloated = quote_from_ui_reserves("m", 924.0, 1_073_000_000.0)
    checked = validate_sol_curve_quote(bloated, max_virtual_sol=150.0)
    assert checked.pricing_trusted is False

    prev = quote_from_ui_reserves("m", 30.0, 1_073_000_000.0)
    jumped = quote_from_ui_reserves("m", 30.0, 50_000_000.0)  # much higher price
    checked_jump = validate_sol_curve_quote(
        jumped, previous=prev, max_price_jump_ratio=5.0
    )
    assert checked_jump.pricing_trusted is False


def test_reproduce_known_outlier_pattern_from_quote_mismatch():
    # Historic bug used the old 100 bps curve fee; reproduce that exact fill.
    tokens, _ = simulate_buy_tokens(30.0, 1_073_000_000.0, 0.01, fee_bps=100)
    exit_sol = simulate_sell_sol(924.827549275, 1_073_000_000.0, tokens, fee_bps=100)
    assert abs(exit_sol - 0.30194188) < 1e-8


async def test_dry_run_buy_sell_deducts_configurable_fees():
    quote = quote_from_ui_reserves("mint", 30.0, 1_073_000_000.0)
    trading = TradingConfig(priority_fee_sol=0.00005, slippage_pct=15.0)
    fees = FeeConfig(
        pump_protocol_fee_bps=95,
        pumpportal_local_fee_bps=50,
        base_network_fee_sol=0.000005,
        extra_slippage_pct=1.0,
    )
    tokens, _avg, buy_fees, spent = simulate_buy_with_fees(
        quote, 0.01, fees=fees, trading=trading
    )
    assert tokens > 0
    assert spent > 0.01
    assert buy_fees.platform_fee_sol == 0.01 * 0.005
    assert buy_fees.priority_fee_sol == 0.00005
    assert buy_fees.network_fee_sol == 0.000005

    net, sell_fees = simulate_sell_with_fees(
        quote, tokens, fees=fees, trading=trading
    )
    bare = simulate_sell_sol(30.0, 1_073_000_000.0, tokens, fee_bps=95)
    assert net < bare
    assert sell_fees.total_sol > 0

    executor = DryRunExecutor(trading=trading, fees=fees)
    fill = await executor.buy(make_token(), 0.01, quote)
    assert fill.fee_sol > 0
    # amount_sol is principal; fees are tracked separately for exposure/SL.
    assert fill.amount_sol == pytest.approx(0.01)
    assert spent > fill.amount_sol
    position = Position(
        position_id="p1",
        bot_id="bot",
        mint=fill.mint,
        name="n",
        symbol="s",
        creator="c",
        entry_sol=fill.amount_sol,
        token_amount=fill.token_amount,
        entry_price_sol=fill.price_sol,
        opened_at=fill.ts,
        dry_run=True,
        buy_signature=fill.signature,
    )
    sell = await executor.sell(position, quote)
    assert sell.fee_sol > 0
    assert sell.amount_sol < fill.amount_sol


def test_recompute_flags_known_outliers(tmp_path: Path):
    history = TradeHistory(str(tmp_path / "trades.sqlite"))
    bad = ClosedTrade(
        position_id="bad1",
        bot_id="bot",
        mint="9w4PBnSfND5iyfusiFJ8BTb9L2wPVows6xJcvaZ2wiMt",
        name="FUNNY",
        symbol="FUNNY",
        entry_sol=0.01,
        exit_sol=0.30194188,
        token_amount=353973.0,
        pnl_sol=0.29194188,
        pnl_pct=2919.4,
        exit_reason="take_profit",
        opened_at="2026-12-31T10:00:00+00:00",
        closed_at="2026-12-31T10:01:00+00:00",
        dry_run=True,
        buy_signature="b",
        sell_signature="s",
    )
    good = ClosedTrade(
        position_id="good1",
        bot_id="bot",
        mint="8JxoTQ4iEau8WJsSVgKN5U68L9bUZ5ooav4ZBdispump",
        name="OK",
        symbol="OK",
        entry_sol=0.01,
        exit_sol=0.011,
        token_amount=1000.0,
        pnl_sol=0.001,
        pnl_pct=10.0,
        exit_reason="take_profit",
        opened_at="2026-12-31T10:00:00+00:00",
        closed_at="2026-12-31T10:02:00+00:00",
        dry_run=True,
        buy_signature="b",
        sell_signature="s",
        fees_sol=0.0001,
    )
    history.record_closed_trade(bad)
    history.record_closed_trade(good)
    history.close()

    assert classify_outlier(bad.to_dict())
    result = recompute_history(tmp_path / "trades.sqlite", dry_run=True, apply=True)
    assert result["newly_flagged"] == 1
    history = TradeHistory(str(tmp_path / "trades.sqlite"))
    assert history.realized_pnl_sol("bot", dry_run=True, include_invalid=False) == 0.001
    assert abs(
        history.realized_pnl_sol("bot", dry_run=True, include_invalid=True) - (0.001 + 0.29194188)
    ) < 1e-9
    assert history.fees_paid_sol("bot", dry_run=True) == 0.0001
    history.close()


def test_dashboard_skips_zero_price_samples():
    state = DashboardState()
    state.register_bot(
        {
            "id": "bot",
            "name": "n",
            "dry_run": True,
            "take_profit_pct": 25,
            "stop_loss_pct": 15,
            "realized_pnl_sol": 0.0,
            "unrealized_pnl_sol": 0.0,
            "fees_paid_sol": 0.001,
        }
    )
    state.set_positions(
        [
            Position(
                position_id="pos",
                bot_id="bot",
                mint="m",
                name="n",
                symbol="s",
                creator="c",
                entry_sol=0.01,
                token_amount=1000,
                entry_price_sol=0.00001,
                opened_at="2026-12-31T12:00:00+00:00",
                dry_run=True,
                buy_signature="b",
                current_price_sol=0.0,  # bad quote → do not append zero
                current_value_sol=0.0,
            )
        ]
    )
    snap = state.snapshot()
    line = snap["charts"]["prices"]["pos"]["line"]
    assert line
    assert all(point["value"] > 0 for point in line)
    assert snap["totals"]["fees_paid_sol"] == 0.001
