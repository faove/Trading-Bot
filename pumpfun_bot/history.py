"""SQLite trade history, decisions, and open positions."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from pumpfun_bot.models import ClosedTrade, Decision, FeedItem, Fill, Position


SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    bot_id TEXT NOT NULL,
    mint TEXT NOT NULL,
    name TEXT,
    symbol TEXT,
    creator TEXT,
    action TEXT NOT NULL,
    reason TEXT,
    market_cap_sol REAL,
    initial_buy_sol REAL,
    dry_run INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    bot_id TEXT NOT NULL,
    position_id TEXT,
    mint TEXT NOT NULL,
    side TEXT NOT NULL,
    amount_sol REAL,
    token_amount REAL,
    price_sol REAL,
    signature TEXT,
    dry_run INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    position_id TEXT PRIMARY KEY,
    bot_id TEXT NOT NULL,
    mint TEXT NOT NULL,
    name TEXT,
    symbol TEXT,
    creator TEXT,
    entry_sol REAL NOT NULL,
    token_amount REAL NOT NULL,
    entry_price_sol REAL NOT NULL,
    opened_at TEXT NOT NULL,
    dry_run INTEGER NOT NULL,
    buy_signature TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS closed_trades (
    position_id TEXT PRIMARY KEY,
    bot_id TEXT NOT NULL,
    mint TEXT NOT NULL,
    name TEXT,
    symbol TEXT,
    entry_sol REAL NOT NULL,
    exit_sol REAL NOT NULL,
    token_amount REAL NOT NULL,
    pnl_sol REAL NOT NULL,
    pnl_pct REAL NOT NULL,
    exit_reason TEXT,
    opened_at TEXT NOT NULL,
    closed_at TEXT NOT NULL,
    dry_run INTEGER NOT NULL,
    buy_signature TEXT,
    sell_signature TEXT
);
"""


class TradeHistory:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def record_decision(self, bot_id: str, decision: Decision, dry_run: bool) -> FeedItem:
        item = FeedItem(
            ts=decision.token.detected_at,
            bot_id=bot_id,
            mint=decision.token.mint,
            name=decision.token.name,
            symbol=decision.token.symbol,
            creator=decision.token.creator,
            action=decision.action,
            reason=decision.reason,
            market_cap_sol=decision.token.market_cap_sol,
            initial_buy_sol=decision.token.initial_buy_sol,
            dry_run=dry_run,
        )
        self._conn.execute(
            """
            INSERT INTO decisions (
                ts, bot_id, mint, name, symbol, creator, action, reason,
                market_cap_sol, initial_buy_sol, dry_run
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.ts,
                item.bot_id,
                item.mint,
                item.name,
                item.symbol,
                item.creator,
                item.action,
                item.reason,
                item.market_cap_sol,
                item.initial_buy_sol,
                int(dry_run),
            ),
        )
        self._conn.commit()
        return item

    def record_fill(self, bot_id: str, position_id: str, fill: Fill) -> None:
        self._conn.execute(
            """
            INSERT INTO fills (
                ts, bot_id, position_id, mint, side, amount_sol, token_amount,
                price_sol, signature, dry_run
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fill.ts,
                bot_id,
                position_id,
                fill.mint,
                fill.side,
                fill.amount_sol,
                fill.token_amount,
                fill.price_sol,
                fill.signature,
                int(fill.dry_run),
            ),
        )
        self._conn.commit()

    def upsert_position(self, position: Position) -> None:
        self._conn.execute(
            """
            INSERT INTO positions (
                position_id, bot_id, mint, name, symbol, creator, entry_sol,
                token_amount, entry_price_sol, opened_at, dry_run, buy_signature, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(position_id) DO UPDATE SET status=excluded.status
            """,
            (
                position.position_id,
                position.bot_id,
                position.mint,
                position.name,
                position.symbol,
                position.creator,
                position.entry_sol,
                position.token_amount,
                position.entry_price_sol,
                position.opened_at,
                int(position.dry_run),
                position.buy_signature,
                position.status,
            ),
        )
        self._conn.commit()

    def record_closed_trade(self, trade: ClosedTrade) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO closed_trades (
                position_id, bot_id, mint, name, symbol, entry_sol, exit_sol,
                token_amount, pnl_sol, pnl_pct, exit_reason, opened_at, closed_at,
                dry_run, buy_signature, sell_signature
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trade.position_id,
                trade.bot_id,
                trade.mint,
                trade.name,
                trade.symbol,
                trade.entry_sol,
                trade.exit_sol,
                trade.token_amount,
                trade.pnl_sol,
                trade.pnl_pct,
                trade.exit_reason,
                trade.opened_at,
                trade.closed_at,
                int(trade.dry_run),
                trade.buy_signature,
                trade.sell_signature,
            ),
        )
        self._conn.execute(
            "UPDATE positions SET status='closed' WHERE position_id=?",
            (trade.position_id,),
        )
        self._conn.commit()

    def load_open_positions(self, bot_id: str | None = None) -> list[Position]:
        if bot_id:
            rows = self._conn.execute(
                "SELECT * FROM positions WHERE status='open' AND bot_id=? ORDER BY opened_at",
                (bot_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM positions WHERE status='open' ORDER BY opened_at"
            ).fetchall()
        return [self._row_to_position(row) for row in rows]

    def recent_decisions(self, limit: int = 80) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM decisions ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def recent_closed_trades(self, limit: int = 80) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM closed_trades ORDER BY closed_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def realized_pnl_sol(self, bot_id: str | None = None) -> float:
        if bot_id:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(pnl_sol), 0) AS total FROM closed_trades WHERE bot_id=?",
                (bot_id,),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(pnl_sol), 0) AS total FROM closed_trades"
            ).fetchone()
        return float(row["total"] if row else 0.0)

    @staticmethod
    def _row_to_position(row: sqlite3.Row) -> Position:
        return Position(
            position_id=row["position_id"],
            bot_id=row["bot_id"],
            mint=row["mint"],
            name=row["name"] or "",
            symbol=row["symbol"] or "",
            creator=row["creator"] or "",
            entry_sol=float(row["entry_sol"]),
            token_amount=float(row["token_amount"]),
            entry_price_sol=float(row["entry_price_sol"]),
            opened_at=row["opened_at"],
            dry_run=bool(row["dry_run"]),
            buy_signature=row["buy_signature"] or "",
            status=row["status"],
        )
