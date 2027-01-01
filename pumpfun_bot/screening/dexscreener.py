"""DexScreener confirmation lookups and price polling for paper screening."""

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


def _pick_best_pair(pairs: list[dict[str, Any]], mint: str) -> dict[str, Any] | None:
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

    def sort_key(pair: dict[str, Any]) -> tuple[float, float]:
        quote = pair.get("quoteToken") if isinstance(pair.get("quoteToken"), dict) else {}
        quote_addr = str(quote.get("address") or "")
        sol_bonus = 1.0 if quote_addr == WRAPPED_SOL else 0.0
        return (sol_bonus, _pair_liquidity_usd(pair))

    matching.sort(key=sort_key, reverse=True)
    return matching[0]


def enrich_candidate_from_pair(candidate: CandidateToken, pair: dict[str, Any]) -> CandidateToken:
    volume = pair.get("volume") if isinstance(pair.get("volume"), dict) else {}
    price_change = pair.get("priceChange") if isinstance(pair.get("priceChange"), dict) else {}
    boosts = pair.get("boosts") if isinstance(pair.get("boosts"), dict) else {}
    liquidity_usd = _pair_liquidity_usd(pair)
    market_cap = _as_float(pair.get("marketCap") or pair.get("fdv") or candidate.market_cap_usd)
    created_ms = _as_int(pair.get("pairCreatedAt"))
    age_minutes = 0.0
    if created_ms > 0:
        age_minutes = max((time.time() * 1000 - created_ms) / 60000.0, 0.0)

    vol_1h = _as_float(volume.get("h1"))
    vol_24h = _as_float(volume.get("h24"))
    # Prefer Dex confirmation when present; keep Jupiter organic stats.
    if liquidity_usd > 0:
        candidate.liquidity_usd = liquidity_usd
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
    candidate.price_native_sol = _as_float(pair.get("priceNative"), candidate.price_native_sol)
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
    ) -> None:
        self.http = http
        self.tokens_url = tokens_url
        self.batch_size = max(1, min(int(batch_size), MAX_MINTS_PER_BATCH))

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
            # Sequential batches already enforced by RateLimitedHttp lock + loop.
        return pairs

    async def confirm_candidates(
        self, candidates: list[CandidateToken]
    ) -> tuple[list[CandidateToken], list[tuple[CandidateToken, str]]]:
        if not candidates:
            return [], []
        pairs = await self.fetch_pairs_for_mints([c.mint for c in candidates])
        confirmed: list[CandidateToken] = []
        missing: list[tuple[CandidateToken, str]] = []
        for candidate in candidates:
            pair = _pick_best_pair(pairs, candidate.mint)
            if pair is None:
                missing.append((candidate, "sin par DexScreener"))
                continue
            confirmed.append(enrich_candidate_from_pair(candidate, pair))
        logger.info(
            "DexScreener: %s confirmados, %s sin par de %s candidatos.",
            len(confirmed),
            len(missing),
            len(candidates),
        )
        return confirmed, missing

    async def fetch_price_native_sol(self, mint: str) -> float | None:
        pairs = await self.fetch_pairs_for_mints([mint])
        pair = _pick_best_pair(pairs, mint)
        if pair is None:
            return None
        price = _as_float(pair.get("priceNative"))
        return price if price > 0 else None
