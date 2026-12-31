"""Read live pump.fun prices from the on-chain bonding curve."""

from __future__ import annotations

import logging

from pumpfun_bot.curve import bonding_curve_pda, decode_curve_account, quote_from_ui_reserves
from pumpfun_bot.models import CurveQuote, NewToken
from pumpfun_bot.rpc import SolanaRpc

logger = logging.getLogger(__name__)


class CurvePricer:
    def __init__(self, rpc: SolanaRpc) -> None:
        self.rpc = rpc

    async def quote_mint(self, mint: str, curve_address: str | None = None) -> CurveQuote | None:
        address = curve_address or bonding_curve_pda(mint)
        data = await self.rpc.get_account_base64(address)
        if not data:
            return None
        return decode_curve_account(data, mint)

    async def quote_token(self, token: NewToken) -> CurveQuote | None:
        try:
            quote = await self.quote_mint(token.mint, token.bonding_curve or None)
            if quote is not None:
                return quote
        except Exception as exc:
            logger.debug("curve quote failed for %s: %s", token.mint, exc)
        if token.virtual_sol_reserves > 0 and token.virtual_token_reserves > 0:
            return quote_from_ui_reserves(
                token.mint,
                token.virtual_sol_reserves,
                token.virtual_token_reserves,
            )
        return None
