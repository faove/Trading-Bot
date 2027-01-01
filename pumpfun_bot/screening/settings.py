"""Screening config dataclasses (kept free of pumpfun_bot.config imports)."""

from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_PROTECTED_TICKERS = (
    "BTC",
    "ETH",
    "SOL",
    "USDT",
    "USDC",
    "BNB",
    "XRP",
    "DOGE",
    "ADA",
    "AVAX",
    "TRUMP",
    "BONK",
    "WIF",
    "PEPE",
    "SHIB",
)

DEFAULT_PROTECTED_NAME_FRAGMENTS = (
    "bitcoin",
    "ethereum",
    "solana",
    "tether",
    "usd coin",
    "official trump",
    "dogecoin",
)


@dataclass
class ScreeningFilterConfig:
    min_liquidity_usd: float = 30_000.0
    min_liquidity_mcap_pct: float = 5.0
    max_volume_liquidity_ratio_24h: float = 30.0
    max_top10_holders_pct: float = 30.0
    max_dev_prior_launches: int = 10
    min_pair_age_minutes: float = 30.0
    require_price_native: bool = True
    reject_missing_dex_pair: bool = True
    protected_tickers: list[str] = field(
        default_factory=lambda: list(DEFAULT_PROTECTED_TICKERS)
    )
    protected_name_fragments: list[str] = field(
        default_factory=lambda: list(DEFAULT_PROTECTED_NAME_FRAGMENTS)
    )


@dataclass
class ScoringConfig:
    weight_volume_1h: float = 25.0
    weight_organic_buyers: float = 20.0
    weight_organic_buy_volume: float = 15.0
    weight_trend_1h: float = 20.0
    weight_organic_score: float = 15.0
    penalty_boosts: float = 20.0
    penalty_top_holders: float = 10.0
    volume_1h_cap_usd: float = 250_000.0
    organic_buyers_cap: float = 50.0
    organic_buy_volume_cap_usd: float = 50_000.0
    trend_1h_cap_pct: float = 40.0
    organic_score_cap: float = 100.0
    boosts_soft_cap: float = 5.0
    top_holders_soft_start_pct: float = 15.0
    top_holders_soft_cap_pct: float = 30.0
    min_score_to_enter: float = 45.0


@dataclass
class PaperExitConfig:
    take_profit_pct: float = 50.0
    take_profit_sell_fraction: float = 0.5
    stop_loss_pct: float = 25.0
    trailing_stop_pct: float = 20.0
    max_hold_seconds: float = 86_400.0
    min_hold_seconds: float = 30.0
