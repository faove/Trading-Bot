"""In-memory snapshot shared by the engine and the local dashboard."""

from __future__ import annotations

import threading
from collections import deque
from typing import Any

from pumpfun_bot.models import ClosedTrade, FeedItem, Position, iso_now
from pumpfun_bot.sol_usdt import SolUsdtQuote, unavailable_quote


class DashboardState:
    def __init__(self, feed_limit: int = 120) -> None:
        self._lock = threading.Lock()
        self._bots: dict[str, dict[str, Any]] = {}
        self._feed: deque[dict[str, Any]] = deque(maxlen=feed_limit)
        self._positions: dict[str, dict[str, Any]] = {}
        self._trades: deque[dict[str, Any]] = deque(maxlen=feed_limit)
        self._updated_at = iso_now()
        self._sol_price: dict[str, Any] = unavailable_quote("not_fetched").to_dict()

    def register_bot(self, bot: dict[str, Any]) -> None:
        with self._lock:
            self._bots[bot["id"]] = dict(bot)
            self._updated_at = iso_now()

    def update_bot(self, bot_id: str, **fields: Any) -> None:
        with self._lock:
            current = self._bots.setdefault(bot_id, {"id": bot_id})
            current.update(fields)
            self._updated_at = iso_now()

    def add_feed(self, item: FeedItem) -> None:
        with self._lock:
            self._feed.appendleft(item.to_dict())
            self._updated_at = iso_now()

    def set_positions(self, positions: list[Position]) -> None:
        with self._lock:
            self._positions = {position.position_id: position.to_dict() for position in positions}
            self._updated_at = iso_now()

    def add_trade(self, trade: ClosedTrade) -> None:
        with self._lock:
            self._trades.appendleft(trade.to_dict())
            self._updated_at = iso_now()

    def load_trades(self, trades: list[dict[str, Any]]) -> None:
        with self._lock:
            self._trades = deque(trades, maxlen=self._trades.maxlen)
            self._updated_at = iso_now()

    def set_sol_price(self, quote: SolUsdtQuote | dict[str, Any]) -> None:
        payload = quote.to_dict() if isinstance(quote, SolUsdtQuote) else dict(quote)
        with self._lock:
            self._sol_price = payload
            self._updated_at = iso_now()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            bots = list(self._bots.values())
            positions = list(self._positions.values())
            trades = list(self._trades)
            feed = list(self._feed)
            realized = sum(float(bot.get("realized_pnl_sol") or 0.0) for bot in bots)
            unrealized = sum(float(bot.get("unrealized_pnl_sol") or 0.0) for bot in bots)
            dry_run_values = [bool(bot.get("dry_run", True)) for bot in bots] or [True]
            return {
                "updated_at": self._updated_at,
                "dry_run": all(dry_run_values),
                "sol_price": dict(self._sol_price),
                "bots": bots,
                "feed": feed,
                "positions": positions,
                "trades": trades,
                "totals": {
                    "bots": len(bots),
                    "open_positions": len(positions),
                    "closed_trades": len(trades),
                    "realized_pnl_sol": realized,
                    "unrealized_pnl_sol": unrealized,
                    "total_pnl_sol": realized + unrealized,
                },
            }
