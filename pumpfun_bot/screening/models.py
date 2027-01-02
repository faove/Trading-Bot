"""Dataclasses for paper screening discovery, scores, and simulated trades."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from pumpfun_bot.models import iso_now


@dataclass
class CandidateToken:
    mint: str
    name: str
    symbol: str
    launchpad: str = ""
    creator: str = ""
    created_at: str = ""
    usd_price: float = 0.0
    price_native_sol: float = 0.0
    liquidity_usd: float = 0.0
    liquidity_sol: float = 0.0
    market_cap_usd: float = 0.0
    volume_1h_usd: float = 0.0
    volume_24h_usd: float = 0.0
    buy_volume_1h_usd: float = 0.0
    organic_buy_volume_1h_usd: float = 0.0
    num_organic_buyers_1h: int = 0
    price_change_1h_pct: float = 0.0
    price_change_24h_pct: float = 0.0
    top_holders_pct: float = 0.0
    holder_count: int = 0
    dev_mints: int = 0
    dev_migrations: int = 0
    organic_score: float = 0.0
    boosts_active: int = 0
    pair_created_at_ms: int = 0
    pair_age_minutes: float = 0.0
    dex_id: str = ""
    pair_address: str = ""
    quote_mint: str = ""
    source_window: str = "1h"
    score: float = 0.0
    score_breakdown: dict[str, float] = field(default_factory=dict)
    raw_jupiter: dict[str, Any] = field(default_factory=dict)
    raw_dex: dict[str, Any] = field(default_factory=dict)
    detected_at: str = field(default_factory=iso_now)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("raw_jupiter", None)
        data.pop("raw_dex", None)
        return data


@dataclass
class Rejection:
    mint: str
    name: str
    symbol: str
    reason: str
    score: float = 0.0
    liquidity_usd: float = 0.0
    market_cap_usd: float = 0.0
    ts: str = field(default_factory=iso_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PaperPosition:
    position_id: str
    mint: str
    name: str
    symbol: str
    entry_sol: float
    remaining_sol_basis: float
    token_amount: float
    remaining_token_amount: float
    entry_price_sol: float
    high_water_price_sol: float
    opened_at: str
    score: float
    status: str = "open"  # open | closed
    take_profit_taken: bool = False
    realized_pnl_sol: float = 0.0
    last_price_sol: float = 0.0
    last_reason: str = ""
    pair_address: str = ""
    quote_mint: str = ""
    liquidity_sol: float = 0.0
    stop_price_sol: float = 0.0  # breakeven / trail floor after partial TP
    fees_paid_sol: float = 0.0
    bot_id: str = "trending-1"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PaperTradeFill:
    position_id: str
    mint: str
    name: str
    symbol: str
    side: str  # buy | sell
    amount_sol: float
    token_amount: float
    price_sol: float
    reason: str
    pnl_sol: float = 0.0
    pnl_pct: float = 0.0
    remaining_open: bool = False
    score: float = 0.0
    fees_sol: float = 0.0
    ts: str = field(default_factory=iso_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PaperSummary:
    ts: str
    open_positions: int
    closed_trades: int
    wins: int
    losses: int
    win_rate_pct: float
    avg_pnl_pct: float
    total_pnl_sol: float
    fees_paid_sol: float = 0.0
    rejected_count: int = 0
    scanned_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
