"""Read live pump.fun prices from the on-chain bonding curve."""

from __future__ import annotations

import asyncio
import logging

from pumpfun_bot.config import PricingConfig
from pumpfun_bot.curve import bonding_curve_pda, decode_curve_account, validate_sol_curve_quote
from pumpfun_bot.models import CurveQuote, NewToken
from pumpfun_bot.rpc import SolanaRpc

logger = logging.getLogger(__name__)


class CurvePricer:
    def __init__(
        self,
        rpc: SolanaRpc,
        pricing: PricingConfig | None = None,
        *,
        fetch_attempts: int = 3,
        fetch_backoff_seconds: float = 0.15,
    ) -> None:
        self.rpc = rpc
        self.pricing = pricing or PricingConfig()
        self.fetch_attempts = max(int(fetch_attempts), 1)
        self.fetch_backoff_seconds = max(float(fetch_backoff_seconds), 0.0)
        self._last_good: dict[str, CurveQuote] = {}
        self._reject_logged_mints: set[str] = set()

    def _log_reject_once(self, mint: str, reason: str) -> None:
        if mint in self._reject_logged_mints:
            return
        self._reject_logged_mints.add(mint)
        logger.warning("Cotización rechazada para %s: %s", mint, reason or "no confiable")

    def _sanitize(self, quote: CurveQuote) -> CurveQuote | None:
        cfg = self.pricing
        if cfg.require_sol_quote and not quote.is_sol_quote:
            quote.pricing_trusted = False
            quote.reject_reason = quote.reject_reason or "quote_mint no es SOL"
        if cfg.reject_mayhem and quote.is_mayhem_mode:
            quote.pricing_trusted = False
            quote.reject_reason = quote.reject_reason or "modo mayhem"
        previous = self._last_good.get(quote.mint)
        # Complete/migrated curves are returned (untrusted) so exits can fire.
        if quote.complete:
            quote.pricing_trusted = False
            quote.reject_reason = quote.reject_reason or "curva completa / migrada"
            self._log_reject_once(quote.mint, quote.reject_reason)
            return quote
        quote = validate_sol_curve_quote(
            quote,
            min_virtual_sol=cfg.min_virtual_sol_reserves,
            max_virtual_sol=cfg.max_virtual_sol_reserves,
            previous=previous,
            max_price_jump_ratio=cfg.max_price_jump_ratio,
        )
        if quote.pricing_trusted:
            self._last_good[quote.mint] = quote
            return quote
        self._log_reject_once(quote.mint, quote.reject_reason or "no confiable")
        return None

    async def _fetch_account(self, address: str) -> bytes | None:
        delay = self.fetch_backoff_seconds
        last_exc: Exception | None = None
        for attempt in range(self.fetch_attempts):
            try:
                data = await self.rpc.get_account_base64(address)
                if data:
                    return data
            except Exception as exc:
                last_exc = exc
                logger.debug(
                    "curve account fetch failed for %s (attempt %s/%s): %s",
                    address,
                    attempt + 1,
                    self.fetch_attempts,
                    exc,
                )
            if attempt + 1 < self.fetch_attempts and delay > 0:
                await asyncio.sleep(delay)
                delay *= 2
        if last_exc is not None:
            logger.debug("curve account fetch exhausted for %s: %s", address, last_exc)
        return None

    async def quote_mint(self, mint: str, curve_address: str | None = None) -> CurveQuote | None:
        address = curve_address or bonding_curve_pda(mint)
        data = await self._fetch_account(address)
        if not data:
            return None
        quote = decode_curve_account(data, mint)
        return self._sanitize(quote)

    async def quote_token(self, token: NewToken) -> CurveQuote | None:
        """On-chain only. Never fall back to WS/default reserves for entry pricing."""
        expected = bonding_curve_pda(token.mint)
        if token.bonding_curve and token.bonding_curve != expected:
            self._log_reject_once(
                token.mint,
                f"bonding_curve no coincide con PDA ({token.bonding_curve} != {expected})",
            )
            return None
        address = expected
        data = await self._fetch_account(address)
        if not data:
            self._log_reject_once(token.mint, "curva on-chain ilegible tras reintentos")
            return None
        try:
            on_chain = decode_curve_account(data, token.mint)
        except Exception as exc:
            self._log_reject_once(token.mint, f"decode fallido: {exc}")
            return None
        return self._sanitize(on_chain)

    def last_good(self, mint: str) -> CurveQuote | None:
        return self._last_good.get(mint)
