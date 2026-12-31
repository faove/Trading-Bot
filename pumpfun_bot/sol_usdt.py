"""Fetch and cache a live SOL/USDT spot price for the dashboard."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import aiohttp

from pumpfun_bot.models import iso_now

logger = logging.getLogger(__name__)

BINANCE_URL = "https://api.binance.com/api/v3/ticker/price?symbol=SOLUSDT"
COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd"
JUPITER_URL = (
    "https://api.jup.ag/price/v2?ids=So11111111111111111111111111111111111111112"
)
WRAPPED_SOL_MINT = "So11111111111111111111111111111111111111112"
DEFAULT_REFRESH_SECONDS = 45.0
REQUEST_TIMEOUT_SECONDS = 8.0


@dataclass
class SolUsdtQuote:
    usdt: float | None
    available: bool
    source: str | None = None
    updated_at: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "usdt": self.usdt,
            "available": self.available,
            "source": self.source,
            "updated_at": self.updated_at,
            "error": self.error,
        }


def unavailable_quote(error: str | None = None) -> SolUsdtQuote:
    return SolUsdtQuote(
        usdt=None,
        available=False,
        source=None,
        updated_at=None,
        error=error,
    )


class SolUsdtPriceFeed:
    """Cached SOL/USDT price with Binance → CoinGecko → Jupiter fallbacks."""

    def __init__(
        self,
        session: aiohttp.ClientSession | None = None,
        refresh_seconds: float = DEFAULT_REFRESH_SECONDS,
        sources: list[str] | None = None,
    ) -> None:
        self._session = session
        self._owns_session = session is None
        self.refresh_seconds = max(float(refresh_seconds), 5.0)
        self.sources = sources or ["binance", "coingecko", "jupiter"]
        self._quote = unavailable_quote("not_fetched")
        self._fetched_at_monotonic: float | None = None

    @property
    def quote(self) -> SolUsdtQuote:
        return self._quote

    def cached_quote(self) -> SolUsdtQuote:
        return self._quote

    def is_fresh(self) -> bool:
        if self._fetched_at_monotonic is None:
            return False
        return (time.monotonic() - self._fetched_at_monotonic) < self.refresh_seconds

    async def get_quote(self, force: bool = False) -> SolUsdtQuote:
        if not force and self.is_fresh() and self._quote.available:
            return self._quote
        return await self.refresh()

    async def refresh(self) -> SolUsdtQuote:
        last_error = "all_sources_failed"
        session = await self._ensure_session()
        timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
        for source in self.sources:
            try:
                price = await self._fetch_from_source(session, source, timeout)
                if price is None or price <= 0:
                    last_error = f"{source}:invalid_price"
                    continue
                self._quote = SolUsdtQuote(
                    usdt=float(price),
                    available=True,
                    source=source,
                    updated_at=iso_now(),
                    error=None,
                )
                self._fetched_at_monotonic = time.monotonic()
                logger.debug("SOL/USDT price %.4f from %s", price, source)
                return self._quote
            except Exception as exc:
                last_error = f"{source}:{exc}"
                logger.warning("SOL/USDT fetch failed via %s: %s", source, exc)
        self._quote = unavailable_quote(last_error)
        self._fetched_at_monotonic = time.monotonic()
        return self._quote

    async def close(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self._session

    async def _fetch_from_source(
        self,
        session: aiohttp.ClientSession,
        source: str,
        timeout: aiohttp.ClientTimeout,
    ) -> float | None:
        if source == "binance":
            return await self._fetch_binance(session, timeout)
        if source == "coingecko":
            return await self._fetch_coingecko(session, timeout)
        if source == "jupiter":
            return await self._fetch_jupiter(session, timeout)
        raise ValueError(f"unknown SOL/USDT source: {source}")

    async def _fetch_binance(
        self,
        session: aiohttp.ClientSession,
        timeout: aiohttp.ClientTimeout,
    ) -> float:
        async with session.get(BINANCE_URL, timeout=timeout) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)
        return float(payload["price"])

    async def _fetch_coingecko(
        self,
        session: aiohttp.ClientSession,
        timeout: aiohttp.ClientTimeout,
    ) -> float:
        async with session.get(COINGECKO_URL, timeout=timeout) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)
        return float(payload["solana"]["usd"])

    async def _fetch_jupiter(
        self,
        session: aiohttp.ClientSession,
        timeout: aiohttp.ClientTimeout,
    ) -> float:
        async with session.get(JUPITER_URL, timeout=timeout) as response:
            response.raise_for_status()
            payload = await response.json(content_type=None)
        entry = (payload.get("data") or {}).get(WRAPPED_SOL_MINT) or {}
        price = entry.get("price")
        if price is None:
            raise ValueError("missing jupiter price")
        return float(price)
