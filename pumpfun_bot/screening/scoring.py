"""Heuristic scoring for paper screening candidates."""

from __future__ import annotations

from pumpfun_bot.screening.models import CandidateToken
from pumpfun_bot.screening.settings import ScoringConfig


def _clamp01(value: float) -> float:
    if value <= 0:
        return 0.0
    if value >= 1:
        return 1.0
    return value


def score_candidate(token: CandidateToken, scoring: ScoringConfig) -> float:
    """Mutates token.score / score_breakdown and returns the total score."""
    volume_component = scoring.weight_volume_1h * _clamp01(
        token.volume_1h_usd / max(scoring.volume_1h_cap_usd, 1.0)
    )
    organic_buyers_component = scoring.weight_organic_buyers * _clamp01(
        token.num_organic_buyers_1h / max(scoring.organic_buyers_cap, 1.0)
    )
    organic_buy_vol_component = scoring.weight_organic_buy_volume * _clamp01(
        token.organic_buy_volume_1h_usd / max(scoring.organic_buy_volume_cap_usd, 1.0)
    )
    trend_component = scoring.weight_trend_1h * _clamp01(
        max(token.price_change_1h_pct, 0.0) / max(scoring.trend_1h_cap_pct, 1.0)
    )
    organic_score_component = scoring.weight_organic_score * _clamp01(
        token.organic_score / max(scoring.organic_score_cap, 1.0)
    )

    boost_penalty = scoring.penalty_boosts * _clamp01(
        token.boosts_active / max(scoring.boosts_soft_cap, 1.0)
    )
    holders_span = max(
        scoring.top_holders_soft_cap_pct - scoring.top_holders_soft_start_pct, 1.0
    )
    holders_excess = max(token.top_holders_pct - scoring.top_holders_soft_start_pct, 0.0)
    holders_penalty = scoring.penalty_top_holders * _clamp01(holders_excess / holders_span)

    total = (
        volume_component
        + organic_buyers_component
        + organic_buy_vol_component
        + trend_component
        + organic_score_component
        - boost_penalty
        - holders_penalty
    )
    token.score = round(total, 4)
    token.score_breakdown = {
        "volume_1h": round(volume_component, 4),
        "organic_buyers": round(organic_buyers_component, 4),
        "organic_buy_volume": round(organic_buy_vol_component, 4),
        "trend_1h": round(trend_component, 4),
        "organic_score": round(organic_score_component, 4),
        "boost_penalty": round(-boost_penalty, 4),
        "holders_penalty": round(-holders_penalty, 4),
    }
    return token.score
