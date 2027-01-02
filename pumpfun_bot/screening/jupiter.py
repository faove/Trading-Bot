"""Jupiter trending discovery filtered to pump.fun launchpad tokens."""

from __future__ import annotations

import logging
from typing import Any

from pumpfun_bot.screening.http import RateLimitedHttp
from pumpfun_bot.screening.models import CandidateToken

logger = logging.getLogger(__name__)

DEFAULT_TRENDING_URL = "https://lite-api.jup.ag/tokens/v2/toptrending/{window}"
PUMP_LAUNCHPAD = "pump.fun"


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


def _stats(payload: dict[str, Any], key: str) -> dict[str, Any]:
    raw = payload.get(key) or {}
    return raw if isinstance(raw, dict) else {}


def parse_jupiter_token(payload: dict[str, Any], *, window: str) -> CandidateToken | None:
    mint = str(payload.get("id") or "").strip()
    if not mint:
        return None
    launchpad = str(payload.get("launchpad") or "").strip()
    if launchpad.lower() != PUMP_LAUNCHPAD:
        return None

    audit = payload.get("audit") if isinstance(payload.get("audit"), dict) else {}
    stats_1h = _stats(payload, "stats1h")
    stats_24h = _stats(payload, "stats24h")
    first_pool = payload.get("firstPool") if isinstance(payload.get("firstPool"), dict) else {}
    created_at = str(
        payload.get("createdAt")
        or first_pool.get("createdAt")
        or ""
    ).strip()

    buy_vol_1h = _as_float(stats_1h.get("buyVolume"))
    sell_vol_1h = _as_float(stats_1h.get("sellVolume"))
    buy_vol_24h = _as_float(stats_24h.get("buyVolume"))
    sell_vol_24h = _as_float(stats_24h.get("sellVolume"))

    return CandidateToken(
        mint=mint,
        name=str(payload.get("name") or "").strip() or mint[:8],
        symbol=str(payload.get("symbol") or "").strip() or "?",
        launchpad=launchpad,
        creator=str(payload.get("dev") or "").strip(),
        created_at=created_at,
        usd_price=_as_float(payload.get("usdPrice")),
        liquidity_usd=_as_float(payload.get("liquidity")),
        market_cap_usd=_as_float(payload.get("mcap") or payload.get("fdv")),
        volume_1h_usd=buy_vol_1h + sell_vol_1h,
        volume_24h_usd=buy_vol_24h + sell_vol_24h,
        buy_volume_1h_usd=buy_vol_1h,
        organic_buy_volume_1h_usd=_as_float(stats_1h.get("buyOrganicVolume")),
        num_organic_buyers_1h=_as_int(stats_1h.get("numOrganicBuyers")),
        price_change_1h_pct=_as_float(stats_1h.get("priceChange")),
        price_change_24h_pct=_as_float(stats_24h.get("priceChange")),
        top_holders_pct=_as_float(audit.get("topHoldersPercentage")),
        holder_count=_as_int(payload.get("holderCount")),
        dev_mints=_as_int(audit.get("devMints")),
        dev_migrations=_as_int(audit.get("devMigrations")),
        organic_score=_as_float(payload.get("organicScore")),
        source_window=window,
        raw_jupiter=payload,
    )


class JupiterTrendingClient:
    def __init__(
        self,
        http: RateLimitedHttp,
        *,
        base_url: str = DEFAULT_TRENDING_URL,
        window: str = "1h",
    ) -> None:
        self.http = http
        self.base_url = base_url
        self.window = window

    async def fetch_pump_candidates(self) -> list[CandidateToken]:
        url = self.base_url.format(window=self.window)
        payload = await self.http.get_json(url)
        if not isinstance(payload, list):
            raise RuntimeError(f"unexpected Jupiter trending payload type: {type(payload)}")
        candidates: list[CandidateToken] = []
        skipped = 0
        for item in payload:
            if not isinstance(item, dict):
                skipped += 1
                continue
            parsed = parse_jupiter_token(item, window=self.window)
            if parsed is None:
                skipped += 1
                continue
            candidates.append(parsed)
        logger.info(
            "Jupiter trending/%s: %s pump.fun, %s omitidos (otros launchpads / inválidos).",
            self.window,
            len(candidates),
            skipped,
        )
        return candidates
