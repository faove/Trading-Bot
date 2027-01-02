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
    min_liquidity_usd: float = 100_000.0
    min_volume_24h_usd: float = 50_000.0
    min_volume_liquidity_ratio_24h: float = 0.5
    max_volume_liquidity_ratio_24h: float = 20.0
    min_liquidity_mcap_pct: float = 5.0
    max_top10_holders_pct: float = 35.0
    min_holders: int = 200
    min_organic_score: float = 50.0
    reject_paid_boosts: bool = True
    max_dev_prior_launches: int = 10
    min_pair_age_minutes: float = 60.0
    min_market_cap_usd: float = 100_000.0
    max_market_cap_usd: float = 5_000_000.0
    min_price_change_1h_pct: float = 0.0
    min_price_change_24h_pct: float = 5.0
    max_price_change_1h_pct: float = 80.0
    max_price_change_24h_pct: float = 200.0
    require_sol_price: bool = True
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
    top_holders_soft_cap_pct: float = 35.0
    min_score_to_enter: float = 45.0


@dataclass
class PaperExitConfig:
    take_profit_pct: float = 25.0
    take_profit_sell_fraction: float = 0.5
    stop_loss_pct: float = 12.0
    trailing_stop_pct: float = 22.0
    # Prefer hours in YAML; seconds kept for backward compatibility.
    max_hold_hours: float = 24.0
    max_hold_seconds: float = 0.0  # if >0 overrides hours
    min_hold_seconds: float = 30.0

    @property
    def hold_limit_seconds(self) -> float:
        if self.max_hold_seconds and self.max_hold_seconds > 0:
            return float(self.max_hold_seconds)
        return max(float(self.max_hold_hours), 0.0) * 3600.0


@dataclass
class ScreeningFeeConfig:
    # PumpSwap / constant-product AMM fee (~25 bps typical).
    amm_fee_bps: int = 25
    # Optional aggregator / router fee (Jupiter / PumpPortal-style).
    platform_fee_bps: int = 50
    priority_fee_sol: float = 0.00005
    network_fee_sol: float = 0.000005
    # Small haircut on top of modeled price impact.
    extra_slippage_pct: float = 1.0
