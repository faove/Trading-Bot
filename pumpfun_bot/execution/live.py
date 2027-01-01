"""Live trades via PumpPortal local API. The private key never leaves this process."""

from __future__ import annotations

import logging

import aiohttp
from solders.keypair import Keypair
from solders.transaction import VersionedTransaction

from pumpfun_bot.config import TradingConfig
from pumpfun_bot.curve import simulate_buy_tokens, simulate_sell_sol
from pumpfun_bot.execution.base import Executor
from pumpfun_bot.execution.tx_amounts import parse_confirmed_trade
from pumpfun_bot.execution.tx_guard import TxGuardError, verify_trade_transaction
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
            pool=self.trading.pool,
        )
        max_debit = float(amount_sol) * 1.05 + float(self.trading.priority_fee_sol) + 0.001
        signature = await self._sign_and_send(
            raw,
            mint=token.mint,
            side="buy",
            max_sol_debit=max_debit,
        )
        await self._await_confirmation(signature)
        tokens_est = 0.0
        if quote is not None:
            tokens_est, _price = simulate_buy_tokens(
                quote.virtual_sol_reserves,
                quote.virtual_token_reserves,
                amount_sol,
            )
        return await self._fill_from_chain(
            signature=signature,
            mint=token.mint,
            side="buy",
            fallback_sol=amount_sol,
            fallback_tokens=tokens_est,
        )

    async def sell(
        self,
        position: Position,
        quote: CurveQuote | None,
        *,
        pool: str | None = None,
    ) -> Fill:
        pool_name = pool or self.trading.pool
        raw = await self._request_transaction(
            action="sell",
            mint=position.mint,
            amount="100%",
            denominated_in_sol=False,
            pool=pool_name,
        )
        # Sells should not debit large SOL; allow priority/network dust only.
        signature = await self._sign_and_send(
            raw,
            mint=position.mint,
            side="sell",
            max_sol_debit=float(self.trading.priority_fee_sol) + 0.002,
        )
        await self._await_confirmation(signature)
        exit_est = position.current_value_sol or position.entry_sol
        if quote is not None and quote.virtual_sol_reserves > 0:
            exit_est = simulate_sell_sol(
                quote.virtual_sol_reserves,
                quote.virtual_token_reserves,
                position.token_amount,
            )
        return await self._fill_from_chain(
            signature=signature,
            mint=position.mint,
            side="sell",
            fallback_sol=exit_est,
            fallback_tokens=position.token_amount,
        )

    async def _await_confirmation(self, signature: str) -> None:
        await self.rpc.confirm_transaction(
            signature,
            commitment=self.trading.confirm_commitment,
            timeout_seconds=self.trading.confirm_timeout_seconds,
            poll_interval_seconds=self.trading.confirm_poll_seconds,
        )

    async def _fill_from_chain(
        self,
        *,
        signature: str,
        mint: str,
        side: str,
        fallback_sol: float,
        fallback_tokens: float,
    ) -> Fill:
        tx = None
        try:
            tx = await self.rpc.get_transaction(
                signature,
                commitment=self.trading.confirm_commitment,
            )
        except Exception as exc:
            logger.warning(
                "No se pudo leer la transacción confirmada %s: %s. Usando estimación.",
                signature,
                exc,
            )
        parsed = parse_confirmed_trade(
            tx,
            wallet=self.public_key,
            mint=mint,
            side=side,
            fallback_sol=fallback_sol,
            fallback_tokens=fallback_tokens,
        )
        if parsed.estimated:
            logger.warning(
                "Montos %s de %s marcados como estimación (firma=%s).",
                side,
                mint,
                signature,
            )
        else:
            logger.info(
                "Montos on-chain %s %s: sol=%.6f tokens=%.6f fee=%.6f "
                "pumpportal≈%.6f firma=%s",
                side,
                mint,
                parsed.amount_sol,
                parsed.token_amount,
                parsed.fee_sol,
                parsed.platform_fee_sol,
                signature,
            )
        return Fill(
            mint=mint,
            side=side,
            amount_sol=parsed.amount_sol,
            token_amount=parsed.token_amount,
            price_sol=parsed.price_sol,
            signature=signature,
            dry_run=False,
            estimated=parsed.estimated,
            fee_sol=parsed.fee_sol,
            platform_fee_sol=parsed.platform_fee_sol,
        )

    async def _request_transaction(
        self,
        action: str,
        mint: str,
        amount: float | str,
        denominated_in_sol: bool,
        pool: str,
    ) -> bytes:
        payload = {
            "publicKey": self.public_key,
            "action": action,
            "mint": mint,
            "amount": amount,
            "denominatedInSol": "true" if denominated_in_sol else "false",
            "slippage": self.trading.slippage_pct,
            "priorityFee": self.trading.priority_fee_sol,
            "pool": pool,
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

    async def _sign_and_send(
        self,
        raw_tx: bytes,
        *,
        mint: str,
        side: str,
        max_sol_debit: float,
    ) -> str:
        try:
            unsigned = verify_trade_transaction(
                raw_tx,
                wallet=self.public_key,
                mint=mint,
                side=side,
                max_sol_debit=max_sol_debit,
            )
        except TxGuardError as exc:
            logger.error("Tx rechazada antes de firmar (%s %s): %s", side, mint, exc)
            raise RuntimeError(f"tx guard: {exc}") from exc
        signed = VersionedTransaction(unsigned.message, [self.keypair])
        return await self.rpc.send_raw_transaction(
            bytes(signed),
            skip_preflight=self.trading.skip_preflight,
        )
