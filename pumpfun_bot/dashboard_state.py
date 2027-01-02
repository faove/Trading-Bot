"""In-memory snapshot shared by the engine and the local dashboard."""

from __future__ import annotations

import threading
from collections import deque
from typing import Any

from pumpfun_bot.charts import (
    append_price_sample,
    build_candles,
    cumulative_pnl_points,
    price_levels,
    unix_seconds,
)
from pumpfun_bot.models import ClosedTrade, FeedItem, Position, iso_now
from pumpfun_bot.sol_usdt import SolUsdtQuote, unavailable_quote


class DashboardState:
    def __init__(self, feed_limit: int = 120) -> None:
        self._lock = threading.Lock()
        self._bots: dict[str, dict[str, Any]] = {}
        self._feed: deque[dict[str, Any]] = deque(maxlen=feed_limit)
        self._positions: dict[str, dict[str, Any]] = {}
        self._trades: deque[dict[str, Any]] = deque(maxlen=feed_limit)
        self._pnl_history: list[dict[str, Any]] = []
        self._closed_trades_total = 0
        self._updated_at = iso_now()
        self._sol_price: dict[str, Any] = unavailable_quote("not_fetched").to_dict()
        self._price_series: dict[str, list[dict[str, Any]]] = {}
        self._position_meta: dict[str, dict[str, Any]] = {}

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
        """Replace the entire open-position set (single-bot / tests)."""
        with self._lock:
            self._positions = {}
            self._ingest_positions_locked(positions, replace_series=True)

    def set_bot_positions(self, bot_id: str, positions: list[Position]) -> None:
        """Replace only one bot's open positions; keep other bots intact."""
        with self._lock:
            stale_ids = [
                pid
                for pid, raw in self._positions.items()
                if raw.get("bot_id") == bot_id
            ]
            for pid in stale_ids:
                self._positions.pop(pid, None)
                self._price_series.pop(pid, None)
                self._position_meta.pop(pid, None)
            self._ingest_positions_locked(positions, replace_series=False)

    def _ingest_positions_locked(
        self,
        positions: list[Position],
        *,
        replace_series: bool,
    ) -> None:
        now = unix_seconds(iso_now())
        for position in positions:
            self._positions[position.position_id] = position.to_dict()
            series = self._price_series.setdefault(position.position_id, [])
            price = float(position.current_price_sol or position.entry_price_sol or 0.0)
            entry_price = float(position.entry_price_sol or 0.0)
            # Never chart a literal zero (looks like a crash to 0.00); keep last good.
            if not series and position.opened_at and entry_price > 0:
                append_price_sample(
                    series,
                    time=unix_seconds(position.opened_at),
                    price_sol=entry_price,
                )
            if price > 0:
                append_price_sample(series, time=now, price_sol=price)
            bot = self._bots.get(position.bot_id) or {}
            levels = price_levels(
                entry_sol=float(position.entry_sol),
                token_amount=float(position.token_amount),
                entry_price_sol=float(position.entry_price_sol),
                take_profit_pct=float(bot.get("take_profit_pct") or 25.0),
                stop_loss_pct=float(bot.get("stop_loss_pct") or 15.0),
            )
            self._position_meta[position.position_id] = {
                "position_id": position.position_id,
                "mint": position.mint,
                "symbol": position.symbol,
                "name": position.name,
                "opened_at": position.opened_at,
                "entry_sol": position.entry_sol,
                **levels,
            }
        if replace_series:
            open_ids = set(self._positions)
            stale = [pid for pid in self._price_series if pid not in open_ids]
            for pid in stale:
                self._price_series.pop(pid, None)
                self._position_meta.pop(pid, None)
        self._updated_at = iso_now()

    def add_trade(self, trade: ClosedTrade) -> None:
        with self._lock:
            self._trades.appendleft(trade.to_dict())
            self._updated_at = iso_now()

    def load_trades(self, trades: list[dict[str, Any]]) -> None:
        with self._lock:
            self._trades = deque(trades, maxlen=self._trades.maxlen)
            self._updated_at = iso_now()

    def set_pnl_history(
        self,
        trades: list[dict[str, Any]],
        *,
        closed_count: int | None = None,
    ) -> None:
        with self._lock:
            self._pnl_history = [
                {
                    "closed_at": row.get("closed_at"),
                    "pnl_sol": float(row.get("pnl_sol") or 0.0),
                }
                for row in trades
            ]
            self._closed_trades_total = (
                int(closed_count)
                if closed_count is not None
                else len(self._pnl_history)
            )
            self._updated_at = iso_now()

    def append_pnl_point(self, closed_at: str, pnl_sol: float) -> None:
        with self._lock:
            self._pnl_history.append(
                {"closed_at": closed_at, "pnl_sol": float(pnl_sol or 0.0)}
            )
            self._closed_trades_total = max(
                self._closed_trades_total + 1,
                len(self._pnl_history),
            )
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
            fees_paid = sum(float(bot.get("fees_paid_sol") or 0.0) for bot in bots)
            dry_run_values = [bool(bot.get("dry_run", True)) for bot in bots] or [True]
            dry_run = all(dry_run_values)
            started_at = None
            closed_total = self._closed_trades_total
            if bots:
                started_at = bots[0].get("started_at")
                closed_total = int(bots[0].get("closed_trades_total") or closed_total)
            pnl_series = cumulative_pnl_points(
                self._pnl_history,
                started_at=str(started_at) if started_at else None,
                unrealized_pnl_sol=unrealized,
                now_ts=self._updated_at,
            )
            price_charts: dict[str, Any] = {}
            for position_id, series in self._price_series.items():
                meta = dict(self._position_meta.get(position_id) or {})
                meta["line"] = list(series)
                meta["candles"] = build_candles(series)
                price_charts[position_id] = meta
            mode_label = "simulación" if dry_run else "real"
            return {
                "updated_at": self._updated_at,
                "dry_run": dry_run,
                "history_scope": {
                    "dry_run": dry_run,
                    "mode_label": mode_label,
                    "closed_trades_total": closed_total,
                    "totals_cover": "all_stored_history_current_mode",
                },
                "sol_price": dict(self._sol_price),
                "bots": bots,
                "feed": feed,
                "positions": positions,
                "trades": trades,
                "charts": {
                    "pnl": pnl_series,
                    "prices": price_charts,
                },
                "totals": {
                    "bots": len(bots),
                    "open_positions": len(positions),
                    "closed_trades": closed_total,
                    "realized_pnl_sol": realized,
                    "unrealized_pnl_sol": unrealized,
                    "total_pnl_sol": realized + unrealized,
                    "fees_paid_sol": fees_paid,
                },
            }
