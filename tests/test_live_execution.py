"""Offline tests for live confirmation, amount parsing, and sell retry."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from pumpfun_bot.config import TradingConfig
from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.engine import TradingEngine
from pumpfun_bot.execution.live import LiveExecutor
from pumpfun_bot.history import TradeHistory
from pumpfun_bot.models import CurveQuote, Fill, NewToken, Position
from pumpfun_bot.rpc import (
    ConfirmationTimeoutError,
    SolanaRpc,
    TransactionFailedError,
)
from tests.conftest import make_config, make_position, make_token


class FakeRpc(SolanaRpc):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8899")
        self.sent: list[bytes] = []
        self.status_queue: list[dict[str, Any] | None] = []
        self.tx_result: dict[str, Any] | None = None
        self.token_balances: dict[str, float | None] = {}
        self.confirm_calls = 0

    async def call(self, method: str, params: list[Any] | None = None) -> Any:
        raise AssertionError(f"unexpected RPC call {method}")

    async def send_raw_transaction(self, raw_tx: bytes, skip_preflight: bool = True) -> str:
        self.sent.append(raw_tx)
        return "Sig1111111111111111111111111111111111111111111111111111111111111111111111111"

    async def get_signature_status(self, signature: str) -> dict[str, Any] | None:
        self.confirm_calls += 1
        if self.status_queue:
            return self.status_queue.pop(0)
        # Default: still pending (tests that need success enqueue a confirmed status).
        return None

    async def get_transaction(
        self, signature: str, *, commitment: str = "confirmed"
    ) -> dict[str, Any] | None:
        return self.tx_result

    async def get_token_balance_ui(self, owner: str, mint: str) -> float | None:
        return self.token_balances.get(mint)

    async def close(self) -> None:
        return None


class FakeSession:
    """aiohttp-like session stub; LiveExecutor buy/sell will mock request path."""

    pass


def _sample_tx(*, wallet: str, mint: str, side: str) -> dict[str, Any]:
    if side == "buy":
        sol_pre, sol_post = 2_000_000_000, 1_989_950_000
        token_pre, token_post = 0.0, 1500.0
    else:
        sol_pre, sol_post = 1_000_000_000, 1_011_500_000
        token_pre, token_post = 1500.0, 0.0
    return {
        "transaction": {
            "message": {"accountKeys": [{"pubkey": wallet, "signer": True, "writable": True}]}
        },
        "meta": {
            "err": None,
            "fee": 5000,
            "preBalances": [sol_pre],
            "postBalances": [sol_post],
            "preTokenBalances": (
                []
                if token_pre == 0
                else [
                    {
                        "mint": mint,
                        "owner": wallet,
                        "uiTokenAmount": {"uiAmount": token_pre},
                    }
                ]
            ),
            "postTokenBalances": (
                []
                if token_post == 0
                else [
                    {
                        "mint": mint,
                        "owner": wallet,
                        "uiTokenAmount": {"uiAmount": token_post},
                    }
                ]
            ),
        },
    }


class StubLiveExecutor(LiveExecutor):
    """Bypass PumpPortal + signing; exercise confirm + amount path."""

    def __init__(self, rpc: FakeRpc, trading: TradingConfig, public_key: str) -> None:
        self.rpc = rpc
        self.trading = trading
        self.session = FakeSession()  # type: ignore[assignment]
        self.public_key = public_key
        self.keypair = None  # unused

    async def _request_transaction(self, *args: Any, **kwargs: Any) -> bytes:
        return b"raw-tx"

    async def _sign_and_send(self, raw_tx: bytes, **kwargs) -> str:
        return await self.rpc.send_raw_transaction(raw_tx, skip_preflight=False)


async def test_confirm_transaction_success_and_failure_and_timeout():
    rpc = FakeRpc()
    rpc.status_queue = [
        None,
        {"confirmationStatus": "processed", "err": None},
        {"confirmationStatus": "confirmed", "err": None, "confirmations": 32},
    ]
    status = await rpc.confirm_transaction(
        "sig",
        commitment="confirmed",
        timeout_seconds=2.0,
        poll_interval_seconds=0.01,
    )
    assert status["confirmationStatus"] == "confirmed"

    rpc.status_queue = [{"confirmationStatus": "confirmed", "err": {"InstructionError": [0, "Custom"]}}]
    with pytest.raises(TransactionFailedError):
        await rpc.confirm_transaction("sig-fail", timeout_seconds=1.0, poll_interval_seconds=0.01)

    rpc.status_queue = [None, None, None]
    with pytest.raises(ConfirmationTimeoutError):
        await rpc.confirm_transaction(
            "sig-timeout",
            timeout_seconds=0.05,
            poll_interval_seconds=0.01,
        )


async def test_live_buy_waits_for_confirmation_and_uses_on_chain_amounts():
    rpc = FakeRpc()
    rpc.status_queue = [
        {"confirmationStatus": "confirmed", "err": None, "confirmations": 1},
    ]
    trading = TradingConfig(
        skip_preflight=False,
        confirm_timeout_seconds=5,
        confirm_poll_seconds=0.01,
    )
    wallet = "Wallet1111111111111111111111111111111111111"
    token = make_token()
    rpc.tx_result = _sample_tx(wallet=wallet, mint=token.mint, side="buy")
    executor = StubLiveExecutor(rpc, trading, wallet)
    quote = CurveQuote(
        mint=token.mint,
        virtual_sol_reserves=30.0,
        virtual_token_reserves=1_073_000_000.0,
        real_sol_reserves=0.0,
        real_token_reserves=0.0,
        token_total_supply=1_000_000_000.0,
        complete=False,
        price_sol=0.00003,
        market_cap_sol=30.0,
    )
    fill = await executor.buy(token, 0.01, quote)
    assert fill.dry_run is False
    assert fill.estimated is False
    assert abs(fill.amount_sol - 0.01005) < 1e-12
    assert fill.token_amount == 1500.0
    assert fill.fee_sol > 0
    assert rpc.confirm_calls >= 1


async def test_live_buy_raises_on_failed_confirmation_so_no_fill():
    rpc = FakeRpc()
    rpc.status_queue = [{"confirmationStatus": "confirmed", "err": {"err": "fail"}}]
    trading = TradingConfig(confirm_timeout_seconds=2, confirm_poll_seconds=0.01)
    executor = StubLiveExecutor(rpc, trading, "Wallet1111111111111111111111111111111111111")
    with pytest.raises(TransactionFailedError):
        await executor.buy(make_token(), 0.01, None)


async def test_live_buy_raises_on_confirmation_timeout():
    rpc = FakeRpc()
    rpc.status_queue = [None, None, None, None, None]
    trading = TradingConfig(confirm_timeout_seconds=0.05, confirm_poll_seconds=0.01)
    executor = StubLiveExecutor(rpc, trading, "Wallet1111111111111111111111111111111111111")
    with pytest.raises(ConfirmationTimeoutError):
        await executor.buy(make_token(), 0.01, None)


class FailingSellExecutor:
    dry_run = False

    def __init__(self) -> None:
        self.sell_calls = 0
        self.public_key = "Wallet1111111111111111111111111111111111111"

    async def buy(self, token: NewToken, amount_sol: float, quote: CurveQuote | None) -> Fill:
        raise AssertionError("buy should not run")

    async def sell(self, position: Position, quote: CurveQuote | None) -> Fill:
        self.sell_calls += 1
        raise RuntimeError("rpc sell failed")


class EventuallySucceedingSellExecutor(FailingSellExecutor):
    def __init__(self, fail_times: int = 1) -> None:
        super().__init__()
        self.fail_times = fail_times

    async def sell(self, position: Position, quote: CurveQuote | None) -> Fill:
        self.sell_calls += 1
        if self.sell_calls <= self.fail_times:
            raise RuntimeError("temporary sell failure")
        return Fill(
            mint=position.mint,
            side="sell",
            amount_sol=0.012,
            token_amount=position.token_amount,
            price_sol=0.000012,
            signature="sig-ok",
            dry_run=False,
            estimated=False,
            fee_sol=0.000005,
            platform_fee_sol=0.00006,
        )


class _FlatTrustedPricer:
    async def quote_token(self, token):
        from pumpfun_bot.curve import quote_from_ui_reserves

        return quote_from_ui_reserves(token.mint, 30.0, 1_073_000_000.0)

    async def quote_mint(self, mint: str, curve_address: str | None = None):
        from pumpfun_bot.curve import quote_from_ui_reserves

        return quote_from_ui_reserves(mint, 30.0, 1_073_000_000.0)


async def test_engine_keeps_position_open_and_retries_failed_sell(tmp_path: Path):
    cfg = make_config(dry_run=False)
    cfg.dashboard.enabled = False
    cfg.trading.sell_retry_base_seconds = 0.05
    cfg.trading.sell_retry_max_seconds = 0.2
    cfg.trading.max_hold_seconds = 600.0
    cfg.trading.poll_interval_seconds = 0.05
    cfg.trading.reconcile_wallet_on_start = False
    cfg.history.sqlite_path = str(tmp_path / "live.sqlite")

    state = DashboardState()
    history = TradeHistory(cfg.history.sqlite_path)
    executor = EventuallySucceedingSellExecutor(fail_times=1)
    engine = TradingEngine(
        cfg,
        state=state,
        history=history,
        executor=executor,
        pricer=_FlatTrustedPricer(),
        source=__import__("pumpfun_bot.sources.replay", fromlist=["ReplaySource"]).ReplaySource(
            "data/sample_new_tokens.jsonl", delay_seconds=0.0
        ),
    )
    position = make_position(
        dry_run=False,
        opened_at=(datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(),
    )
    engine.positions[position.position_id] = position

    await engine._close_position(position, "stop_loss", None)
    assert position.position_id in engine.positions
    assert position.sell_attempts == 1
    assert position.last_sell_error
    assert position.next_sell_after
    snapshot = state.snapshot()
    assert any(item["action"] == "sell_fail" for item in snapshot["feed"])

    # Expire backoff and retry successfully via mark_and_exit path.
    position.next_sell_after = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    await engine._mark_and_exit()
    assert position.position_id not in engine.positions
    assert executor.sell_calls == 2
    assert history.recent_closed_trades(limit=5, dry_run=False)
    history.close()


async def test_engine_failed_buy_does_not_open_position_and_feeds(tmp_path: Path):
    cfg = make_config(dry_run=False)
    cfg.dashboard.enabled = False
    cfg.trading.reconcile_wallet_on_start = False
    cfg.history.sqlite_path = str(tmp_path / "live-buy.sqlite")

    class BoomBuy:
        dry_run = False
        public_key = "Wallet1111111111111111111111111111111111111"

        async def buy(self, token, amount_sol, quote):
            raise ConfirmationTimeoutError("not confirmed")

        async def sell(self, position, quote):
            raise AssertionError("sell unused")

    state = DashboardState()
    history = TradeHistory(cfg.history.sqlite_path)
    engine = TradingEngine(
        cfg,
        state=state,
        history=history,
        executor=BoomBuy(),
        pricer=None,
    )
    # Provide a trusted quote so the buy path is reached (failure comes from executor).
    engine.pricer = _FlatTrustedPricer()
    await engine._open_position(make_token(), 0.01)
    assert engine.positions == {}
    feed = state.snapshot()["feed"]
    assert feed
    assert feed[0]["action"] == "buy_fail"
    history.close()


async def test_dry_run_buy_path_unchanged(tmp_path: Path):
    from pumpfun_bot.execution.dry_run import DryRunExecutor

    cfg = make_config(dry_run=True)
    cfg.dashboard.enabled = False
    cfg.history.sqlite_path = str(tmp_path / "dry.sqlite")
    history = TradeHistory(cfg.history.sqlite_path)
    engine = TradingEngine(
        cfg,
        history=history,
        executor=DryRunExecutor(),
        pricer=_FlatTrustedPricer(),
    )
    await engine._open_position(make_token(), 0.01)
    assert len(engine.positions) == 1
    pos = next(iter(engine.positions.values()))
    assert pos.dry_run is True
    assert pos.token_amount > 0
    assert pos.entry_sol == 0.01
    history.close()
