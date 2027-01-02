"""Configurable risk filters for paper screening candidates."""

from __future__ import annotations

import re

from pumpfun_bot.screening.models import CandidateToken
from pumpfun_bot.screening.settings import ScreeningFilterConfig

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _normalize_symbol(symbol: str) -> str:
    return _NON_ALNUM.sub("", symbol.lower())


def _normalize_name(name: str) -> str:
    return " ".join(_NON_ALNUM.sub(" ", name.lower()).split())


def evaluate_screening_filters(
    token: CandidateToken,
    filters: ScreeningFilterConfig,
) -> str | None:
    """Return a Spanish rejection reason, or None if the token passes."""
    if not token.mint:
        return "mint vacío"
    if filters.require_sol_price and token.price_native_sol <= 0:
        return "precio SOL no disponible"
    if token.liquidity_usd < filters.min_liquidity_usd:
        return (
            f"liquidez ${token.liquidity_usd:,.0f} "
            f"< mínimo ${filters.min_liquidity_usd:,.0f}"
        )
    if token.volume_24h_usd < filters.min_volume_24h_usd:
        return (
            f"volumen 24h ${token.volume_24h_usd:,.0f} "
            f"< mínimo ${filters.min_volume_24h_usd:,.0f}"
        )
    if token.market_cap_usd > 0:
        if token.market_cap_usd < filters.min_market_cap_usd:
            return (
                f"mcap ${token.market_cap_usd:,.0f} "
                f"< mínimo ${filters.min_market_cap_usd:,.0f}"
            )
        if token.market_cap_usd > filters.max_market_cap_usd:
            return (
                f"mcap ${token.market_cap_usd:,.0f} "
                f"> máximo ${filters.max_market_cap_usd:,.0f}"
            )
        liq_pct = (token.liquidity_usd / token.market_cap_usd) * 100.0
        if liq_pct < filters.min_liquidity_mcap_pct:
            return (
                f"liquidez {liq_pct:.2f}% del market cap "
                f"< mínimo {filters.min_liquidity_mcap_pct:.2f}%"
            )
    if token.liquidity_usd > 0 and token.volume_24h_usd > 0:
        ratio = token.volume_24h_usd / token.liquidity_usd
        if ratio < filters.min_volume_liquidity_ratio_24h:
            return (
                f"volumen 24h {ratio:.2f}x liquidez "
                f"< mínimo {filters.min_volume_liquidity_ratio_24h:.2f}x"
            )
        if ratio > filters.max_volume_liquidity_ratio_24h:
            return (
                f"volumen 24h {ratio:.1f}x liquidez "
                f"> máximo {filters.max_volume_liquidity_ratio_24h:.1f}x"
            )
    if token.top_holders_pct > filters.max_top10_holders_pct:
        return (
            f"top holders {token.top_holders_pct:.2f}% "
            f"> máximo {filters.max_top10_holders_pct:.2f}%"
        )
    if token.holder_count and token.holder_count < filters.min_holders:
        return (
            f"holders {token.holder_count} < mínimo {filters.min_holders}"
        )
    if token.organic_score < filters.min_organic_score:
        return (
            f"organic score {token.organic_score:.1f} "
            f"< mínimo {filters.min_organic_score:.1f}"
        )
    if filters.reject_paid_boosts and token.boosts_active > 0:
        return f"boosts DexScreener activos ({token.boosts_active})"
    if token.dev_mints > filters.max_dev_prior_launches:
        return (
            f"dev con {token.dev_mints} lanzamientos previos "
            f"> máximo {filters.max_dev_prior_launches}"
        )
    if token.pair_age_minutes < filters.min_pair_age_minutes:
        return (
            f"edad del par {token.pair_age_minutes:.1f} min "
            f"< mínimo {filters.min_pair_age_minutes:.1f} min"
        )
    if token.price_change_1h_pct < filters.min_price_change_1h_pct:
        return (
            f"momentum 1h {token.price_change_1h_pct:.2f}% "
            f"< mínimo {filters.min_price_change_1h_pct:.2f}%"
        )
    if token.price_change_24h_pct < filters.min_price_change_24h_pct:
        return (
            f"momentum 24h {token.price_change_24h_pct:.2f}% "
            f"< mínimo {filters.min_price_change_24h_pct:.2f}%"
        )
    if token.price_change_1h_pct > filters.max_price_change_1h_pct:
        return (
            f"spike parabólico 1h {token.price_change_1h_pct:.2f}% "
            f"> máximo {filters.max_price_change_1h_pct:.2f}%"
        )
    if token.price_change_24h_pct > filters.max_price_change_24h_pct:
        return (
            f"spike parabólico 24h {token.price_change_24h_pct:.2f}% "
            f"> máximo {filters.max_price_change_24h_pct:.2f}%"
        )

    symbol_norm = _normalize_symbol(token.symbol)
    for protected in filters.protected_tickers:
        protected_norm = _normalize_symbol(protected)
        if not protected_norm:
            continue
        if symbol_norm == protected_norm:
            return f"ticker imita símbolo conocido ({protected})"

    name_norm = _normalize_name(token.name)
    for fragment in filters.protected_name_fragments:
        frag = _normalize_name(fragment)
        if frag and frag in name_norm:
            return f"nombre imita marca conocida ({fragment})"

    return None
