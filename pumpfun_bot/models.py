"""Shared dataclasses for tokens, decisions, fills, and positions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat()


@dataclass
class NewToken:
    mint: str
    name: str
    symbol: str
    creator: str
    signature: str = ""
    uri: str = ""
    bonding_curve: str = ""
    initial_buy_sol: float = 0.0
    initial_buy_tokens: float = 0.0
    market_cap_sol: float = 0.0
    virtual_sol_reserves: float = 0.0
    virtual_token_reserves: float = 0.0
    is_mayhem_mode: bool = False
    pool: str = "pump"
    source: str = ""
    raw: dict[str, Any] = field(default_factory=dict)
    detected_at: str = field(default_factory=iso_now)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("raw", None)
        return data


@dataclass
class Decision:
    action: str  # buy | skip
    reason: str
    token: NewToken
    amount_sol: float = 0.0


@dataclass
class Fill:
    mint: str
    side: str
    amount_sol: float
    token_amount: float
    price_sol: float
    signature: str
    dry_run: bool
    ts: str = field(default_factory=iso_now)
    estimated: bool = False
    fee_sol: float = 0.0
    platform_fee_sol: float = 0.0
    protocol_fee_sol: float = 0.0
    priority_fee_sol: float = 0.0
    network_fee_sol: float = 0.0


@dataclass
class CurveQuote:
    mint: str
    virtual_sol_reserves: float
    virtual_token_reserves: float
    real_sol_reserves: float
    real_token_reserves: float
    token_total_supply: float
    complete: bool
    price_sol: float
    market_cap_sol: float
    fetched_at: str = field(default_factory=iso_now)
    creator: str = ""
    is_mayhem_mode: bool = False
    is_cashback_coin: bool = False
    quote_mint: str = "11111111111111111111111111111111"
    is_sol_quote: bool = True
    pricing_trusted: bool = True
    reject_reason: str = ""


@dataclass
class Position:
    position_id: str
    bot_id: str
    mint: str
    name: str
    symbol: str
    creator: str
    entry_sol: float
    token_amount: float
    entry_price_sol: float
    opened_at: str
    dry_run: bool
    buy_signature: str
    current_price_sol: float = 0.0
    current_value_sol: float = 0.0
    unrealized_pnl_sol: float = 0.0
    unrealized_pnl_pct: float = 0.0
    status: str = "open"  # open | stuck | closed
    # Last MTM from a trusted SOL quote (None = never quoted successfully).
    last_trusted_value_sol: float | None = None
    last_trusted_price_sol: float | None = None
    # In-memory sell-retry state (not persisted in SQLite).
    sell_attempts: int = 0
    next_sell_after: str = ""
    last_sell_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ClosedTrade:
    position_id: str
    bot_id: str
    mint: str
    name: str
    symbol: str
    entry_sol: float
    exit_sol: float
    token_amount: float
    pnl_sol: float
    pnl_pct: float
    exit_reason: str
    opened_at: str
    closed_at: str
    dry_run: bool
    buy_signature: str
    sell_signature: str
    fees_sol: float = 0.0
    invalid: bool = False
    invalid_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FeedItem:
    ts: str
    bot_id: str
    mint: str
    name: str
    symbol: str
    creator: str
    action: str
    reason: str
    market_cap_sol: float
    initial_buy_sol: float
    dry_run: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
