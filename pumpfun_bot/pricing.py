"""Read live pump.fun prices from the on-chain bonding curve."""

from __future__ import annotations

import logging

from pumpfun_bot.config import PricingConfig
from pumpfun_bot.curve import (
    bonding_curve_pda,
    decode_curve_account,
    quote_from_ui_reserves,
    validate_sol_curve_quote,
)
from pumpfun_bot.models import CurveQuote, NewToken
from pumpfun_bot.rpc import SolanaRpc

logger = logging.getLogger(__name__)


class CurvePricer:
    def __init__(
        self,
        rpc: SolanaRpc,
        pricing: PricingConfig | None = None,
    ) -> None:
        self.rpc = rpc
        self.pricing = pricing or PricingConfig()
        self._last_good: dict[str, CurveQuote] = {}

    def _sanitize(self, quote: CurveQuote) -> CurveQuote | None:
        cfg = self.pricing
        if cfg.require_sol_quote and not quote.is_sol_quote:
            quote.pricing_trusted = False
            quote.reject_reason = quote.reject_reason or "quote_mint no es SOL"
        if cfg.reject_mayhem and quote.is_mayhem_mode:
            quote.pricing_trusted = False
            quote.reject_reason = quote.reject_reason or "modo mayhem"
        previous = self._last_good.get(quote.mint)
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
        logger.warning(
            "Cotización rechazada para %s: %s",
            quote.mint,
            quote.reject_reason or "no confiable",
        )
        return None

    async def quote_mint(self, mint: str, curve_address: str | None = None) -> CurveQuote | None:
        address = curve_address or bonding_curve_pda(mint)
        data = await self.rpc.get_account_base64(address)
        if not data:
            return None
        quote = decode_curve_account(data, mint)
        return self._sanitize(quote)

    async def quote_token(self, token: NewToken) -> CurveQuote | None:
        """Prefer on-chain reserves. Never WS-fallback when on-chain exists but is untrusted."""
        address = token.bonding_curve or bonding_curve_pda(token.mint)
        try:
            data = await self.rpc.get_account_base64(address)
        except Exception as exc:
            logger.debug("curve account fetch failed for %s: %s", token.mint, exc)
            data = None

        if data:
            try:
                on_chain = decode_curve_account(data, token.mint)
            except Exception as exc:
                logger.debug("curve decode failed for %s: %s", token.mint, exc)
                return None
            trusted = self._sanitize(on_chain)
            if trusted is not None:
                return trusted
            # Account exists but is non-SOL / mayhem / impossible — do NOT use WS defaults.
            return None

        # Missing on-chain account: optional launch-time WS reserves only.
        if token.is_mayhem_mode and self.pricing.reject_mayhem:
            return None
        if token.virtual_sol_reserves > 0 and token.virtual_token_reserves > 0:
            fallback = quote_from_ui_reserves(
                token.mint,
                token.virtual_sol_reserves,
                token.virtual_token_reserves,
                is_mayhem_mode=bool(token.is_mayhem_mode),
            )
            return self._sanitize(fallback)
        return None
