"""DexScreener confirmation lookups and SOL-safe price polling."""

from __future__ import annotations

import logging
import time
from typing import Any

from pumpfun_bot.screening.http import RateLimitedHttp
from pumpfun_bot.screening.models import CandidateToken

logger = logging.getLogger(__name__)

DEFAULT_TOKENS_URL = "https://api.dexscreener.com/tokens/v1/solana/{mints}"
WRAPPED_SOL = "So11111111111111111111111111111111111111112"
MAX_MINTS_PER_BATCH = 30


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _pair_liquidity_usd(pair: dict[str, Any]) -> float:
    liquidity = pair.get("liquidity")
    if isinstance(liquidity, dict):
        return _as_float(liquidity.get("usd"))
    return _as_float(liquidity)


def _pair_liquidity_sol(pair: dict[str, Any], *, sol_usd: float | None = None) -> float:
    liquidity = pair.get("liquidity") if isinstance(pair.get("liquidity"), dict) else {}
    sol_side = _as_float(liquidity.get("quote") if False else None)
    # DexScreener uses liquidity.base / liquidity.quote in token units; for SOL pairs
    # quote is often WSOL. Prefer explicit sol field when present.
    if isinstance(liquidity, dict):
        if "sol" in liquidity:
            return _as_float(liquidity.get("sol"))
        quote_amt = _as_float(liquidity.get("quote"))
        quote = pair.get("quoteToken") if isinstance(pair.get("quoteToken"), dict) else {}
        if str(quote.get("address") or "") == WRAPPED_SOL and quote_amt > 0:
            return quote_amt
    usd = _pair_liquidity_usd(pair)
    if usd > 0 and sol_usd and sol_usd > 0:
        return usd / sol_usd
    return 0.0


def quote_is_wsol(pair: dict[str, Any]) -> bool:
    quote = pair.get("quoteToken") if isinstance(pair.get("quoteToken"), dict) else {}
    return str(quote.get("address") or "") == WRAPPED_SOL


def resolve_price_sol(
    pair: dict[str, Any],
    *,
    sol_usd: float | None,
) -> float | None:
    """priceNative only when quote is WSOL; otherwise priceUsd / SOL-USD."""
    if quote_is_wsol(pair):
        native = _as_float(pair.get("priceNative"))
        if native > 0:
            return native
    usd = _as_float(pair.get("priceUsd"))
    if usd > 0 and sol_usd and sol_usd > 0:
        return usd / sol_usd
    return None


def _pick_best_pair(
    pairs: list[dict[str, Any]],
    mint: str,
    *,
    sol_usd: float | None = None,
    prefer_pair_address: str | None = None,
) -> dict[str, Any] | None:
    matching: list[dict[str, Any]] = []
    for pair in pairs:
        base = pair.get("baseToken") if isinstance(pair.get("baseToken"), dict) else {}
        quote = pair.get("quoteToken") if isinstance(pair.get("quoteToken"), dict) else {}
        base_addr = str(base.get("address") or "")
        quote_addr = str(quote.get("address") or "")
        if base_addr == mint or quote_addr == mint:
            matching.append(pair)
    if not matching:
        return None

    if prefer_pair_address:
        for pair in matching:
            if str(pair.get("pairAddress") or "") == prefer_pair_address:
                return pair

    def sort_key(pair: dict[str, Any]) -> tuple[float, float, float]:
        # Prefer WSOL-quoted pools, then highest SOL liquidity, then USD liquidity.
        wsol = 1.0 if quote_is_wsol(pair) else 0.0
        return (
            wsol,
            _pair_liquidity_sol(pair, sol_usd=sol_usd),
            _pair_liquidity_usd(pair),
        )

    matching.sort(key=sort_key, reverse=True)
    return matching[0]


def enrich_candidate_from_pair(
    candidate: CandidateToken,
    pair: dict[str, Any],
    *,
    sol_usd: float | None = None,
) -> CandidateToken:
    volume = pair.get("volume") if isinstance(pair.get("volume"), dict) else {}
    price_change = pair.get("priceChange") if isinstance(pair.get("priceChange"), dict) else {}
    boosts = pair.get("boosts") if isinstance(pair.get("boosts"), dict) else {}
    liquidity_usd = _pair_liquidity_usd(pair)
    liquidity_sol = _pair_liquidity_sol(pair, sol_usd=sol_usd)
    market_cap = _as_float(pair.get("marketCap") or pair.get("fdv") or candidate.market_cap_usd)
    created_ms = _as_int(pair.get("pairCreatedAt"))
    age_minutes = 0.0
    if created_ms > 0:
        age_minutes = max((time.time() * 1000 - created_ms) / 60000.0, 0.0)

    vol_1h = _as_float(volume.get("h1"))
    vol_24h = _as_float(volume.get("h24"))
    if liquidity_usd > 0:
        candidate.liquidity_usd = liquidity_usd
    if liquidity_sol > 0:
        candidate.liquidity_sol = liquidity_sol
    elif liquidity_usd > 0 and sol_usd and sol_usd > 0:
        candidate.liquidity_sol = liquidity_usd / sol_usd
    if market_cap > 0:
        candidate.market_cap_usd = market_cap
    if vol_1h > 0:
        candidate.volume_1h_usd = vol_1h
    if vol_24h > 0:
        candidate.volume_24h_usd = vol_24h
    candidate.price_change_1h_pct = _as_float(
        price_change.get("h1"), candidate.price_change_1h_pct
    )
    candidate.price_change_24h_pct = _as_float(
        price_change.get("h24"), candidate.price_change_24h_pct
    )
    candidate.usd_price = _as_float(pair.get("priceUsd"), candidate.usd_price)
    price_sol = resolve_price_sol(pair, sol_usd=sol_usd)
    if price_sol and price_sol > 0:
        candidate.price_native_sol = price_sol
    candidate.quote_mint = str(
        (pair.get("quoteToken") or {}).get("address")
        if isinstance(pair.get("quoteToken"), dict)
        else ""
    )
    candidate.boosts_active = _as_int(boosts.get("active"))
    candidate.pair_created_at_ms = created_ms
    candidate.pair_age_minutes = age_minutes
    candidate.dex_id = str(pair.get("dexId") or "")
    candidate.pair_address = str(pair.get("pairAddress") or "")
    candidate.raw_dex = pair
    return candidate


class DexScreenerClient:
    def __init__(
        self,
        http: RateLimitedHttp,
        *,
        tokens_url: str = DEFAULT_TOKENS_URL,
        batch_size: int = MAX_MINTS_PER_BATCH,
        sol_usd_provider=None,
    ) -> None:
        self.http = http
        self.tokens_url = tokens_url
        self.batch_size = max(1, min(int(batch_size), MAX_MINTS_PER_BATCH))
        self._sol_usd_provider = sol_usd_provider
        self._cached_sol_usd: float | None = None

    async def _sol_usd(self) -> float | None:
        if self._sol_usd_provider is not None:
            try:
                value = self._sol_usd_provider()
                if asyncio_isawaitable(value):
                    value = await value  # type: ignore[misc]
                if value and float(value) > 0:
                    self._cached_sol_usd = float(value)
                    return self._cached_sol_usd
            except Exception as exc:  # noqa: BLE001
                logger.debug("SOL-USD provider failed: %s", exc)
        return self._cached_sol_usd

    async def fetch_pairs_for_mints(self, mints: list[str]) -> list[dict[str, Any]]:
        pairs: list[dict[str, Any]] = []
        unique = [mint for mint in dict.fromkeys(mints) if mint]
        for start in range(0, len(unique), self.batch_size):
            chunk = unique[start : start + self.batch_size]
            url = self.tokens_url.format(mints=",".join(chunk))
            payload = await self.http.get_json(url)
            if isinstance(payload, list):
                pairs.extend(item for item in payload if isinstance(item, dict))
            elif isinstance(payload, dict):
                nested = payload.get("pairs") or payload.get("data") or []
                if isinstance(nested, list):
                    pairs.extend(item for item in nested if isinstance(item, dict))
        return pairs

    async def confirm_candidates(
        self, candidates: list[CandidateToken]
    ) -> tuple[list[CandidateToken], list[tuple[CandidateToken, str]]]:
        if not candidates:
            return [], []
        sol_usd = await self._sol_usd()
        pairs = await self.fetch_pairs_for_mints([c.mint for c in candidates])
        confirmed: list[CandidateToken] = []
        missing: list[tuple[CandidateToken, str]] = []
        for candidate in candidates:
            pair = _pick_best_pair(pairs, candidate.mint, sol_usd=sol_usd)
            if pair is None:
                missing.append((candidate, "sin par DexScreener"))
                continue
            enriched = enrich_candidate_from_pair(candidate, pair, sol_usd=sol_usd)
            if enriched.price_native_sol <= 0:
                missing.append((candidate, "precio SOL no resoluble (quote no-SOL sin SOL-USD)"))
                continue
            confirmed.append(enriched)
        logger.info(
            "DexScreener: %s confirmados, %s sin par de %s candidatos.",
            len(confirmed),
            len(missing),
            len(candidates),
        )
        return confirmed, missing

    async def fetch_price_for_position(
        self,
        mint: str,
        *,
        pair_address: str | None = None,
    ) -> tuple[float | None, dict[str, Any] | None]:
        """Return (price_sol, pair) using sticky pair when possible."""
        sol_usd = await self._sol_usd()
        pairs = await self.fetch_pairs_for_mints([mint])
        pair = _pick_best_pair(
            pairs,
            mint,
            sol_usd=sol_usd,
            prefer_pair_address=pair_address,
        )
        if pair is None:
            return None, None
        price = resolve_price_sol(pair, sol_usd=sol_usd)
        return (price if price and price > 0 else None), pair

    async def fetch_price_native_sol(self, mint: str) -> float | None:
        price, _pair = await self.fetch_price_for_position(mint)
        return price


def asyncio_isawaitable(value: Any) -> bool:
    import inspect

    return inspect.isawaitable(value)
