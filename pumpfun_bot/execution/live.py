"""Live trades via PumpPortal local API. The private key never leaves this process."""

from __future__ import annotations

import logging

import aiohttp
from solders.keypair import Keypair
from solders.transaction import VersionedTransaction

from pumpfun_bot.config import TradingConfig
from pumpfun_bot.curve import simulate_buy_tokens, simulate_sell_sol
from pumpfun_bot.execution.base import Executor
from pumpfun_bot.models import CurveQuote, Fill, NewToken, Position
from pumpfun_bot.rpc import SolanaRpc

logger = logging.getLogger(__name__)

TRADE_LOCAL_URL = "https://pumpportal.fun/api/trade-local"


class LiveExecutor(Executor):
    dry_run = False

    def __init__(
        self,
        keypair: Keypair,
        rpc: SolanaRpc,
        trading: TradingConfig,
        session: aiohttp.ClientSession,
    ) -> None:
        self.keypair = keypair
        self.rpc = rpc
        self.trading = trading
        self.session = session
        self.public_key = str(keypair.pubkey())

    async def buy(self, token: NewToken, amount_sol: float, quote: CurveQuote | None) -> Fill:
        raw = await self._request_transaction(
            action="buy",
            mint=token.mint,
            amount=amount_sol,
            denominated_in_sol=True,
        )
        signature = await self._sign_and_send(raw)
        tokens_out = 0.0
        price = 0.0
        if quote is not None:
            tokens_out, price = simulate_buy_tokens(
                quote.virtual_sol_reserves,
                quote.virtual_token_reserves,
                amount_sol,
            )
        return Fill(
            mint=token.mint,
            side="buy",
            amount_sol=amount_sol,
            token_amount=tokens_out,
            price_sol=price,
            signature=signature,
            dry_run=False,
        )

    async def sell(self, position: Position, quote: CurveQuote | None) -> Fill:
        raw = await self._request_transaction(
            action="sell",
            mint=position.mint,
            amount="100%",
            denominated_in_sol=False,
        )
        signature = await self._sign_and_send(raw)
        exit_sol = position.current_value_sol
        if quote is not None:
            exit_sol = simulate_sell_sol(
                quote.virtual_sol_reserves,
                quote.virtual_token_reserves,
                position.token_amount,
            )
        price = (exit_sol / position.token_amount) if position.token_amount else 0.0
        return Fill(
            mint=position.mint,
            side="sell",
            amount_sol=exit_sol,
            token_amount=position.token_amount,
            price_sol=price,
            signature=signature,
            dry_run=False,
        )

    async def _request_transaction(
        self,
        action: str,
        mint: str,
        amount: float | str,
        denominated_in_sol: bool,
    ) -> bytes:
        payload = {
            "publicKey": self.public_key,
            "action": action,
            "mint": mint,
            "amount": amount,
            "denominatedInSol": "true" if denominated_in_sol else "false",
            "slippage": self.trading.slippage_pct,
            "priorityFee": self.trading.priority_fee_sol,
            "pool": self.trading.pool,
        }
        timeout = aiohttp.ClientTimeout(total=20)
        async with self.session.post(TRADE_LOCAL_URL, json=payload, timeout=timeout) as response:
            body = await response.read()
            if response.status != 200:
                text = body.decode("utf-8", errors="replace")[:300]
                raise RuntimeError(f"PumpPortal trade-local HTTP {response.status}: {text}")
            if not body:
                raise RuntimeError("PumpPortal trade-local returned an empty body")
            return body

    async def _sign_and_send(self, raw_tx: bytes) -> str:
        unsigned = VersionedTransaction.from_bytes(raw_tx)
        signed = VersionedTransaction(unsigned.message, [self.keypair])
        return await self.rpc.send_raw_transaction(
            bytes(signed),
            skip_preflight=self.trading.skip_preflight,
        )
