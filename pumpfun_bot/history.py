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
    sell_signature TEXT,
    fees_sol REAL NOT NULL DEFAULT 0,
    invalid INTEGER NOT NULL DEFAULT 0,
    invalid_reason TEXT NOT NULL DEFAULT ''
);
"""

_CLOSED_TRADE_MIGRATIONS = (
    ("fees_sol", "REAL NOT NULL DEFAULT 0"),
    ("invalid", "INTEGER NOT NULL DEFAULT 0"),
    ("invalid_reason", "TEXT NOT NULL DEFAULT ''"),
)


def resolve_sqlite_path(configured: str | Path, dry_run: bool) -> Path:
    """Prefer mode-specific DB files; keep using a legacy shared DB if present."""
    configured_path = Path(configured)
    mode = "dry_run" if dry_run else "live"
    stem = configured_path.stem
    if stem.endswith(".dry_run") or stem.endswith(".live"):
        return configured_path
    mode_path = configured_path.with_name(f"{stem}.{mode}{configured_path.suffix}")
    if mode_path.exists():
        return mode_path
    if configured_path.exists():
        # Preserve existing shared history; callers still filter by dry_run.
        return configured_path
    return mode_path


class TradeHistory:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def _migrate(self) -> None:
        existing = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(closed_trades)").fetchall()
        }
        for column, ddl in _CLOSED_TRADE_MIGRATIONS:
            if column not in existing:
                self._conn.execute(f"ALTER TABLE closed_trades ADD COLUMN {column} {ddl}")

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
        return self.record_feed(item)

    def record_feed(self, item: FeedItem) -> FeedItem:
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
                int(item.dry_run),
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
                dry_run, buy_signature, sell_signature, fees_sol, invalid, invalid_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                float(trade.fees_sol or 0.0),
                int(trade.invalid),
                trade.invalid_reason or "",
            ),
        )
        # Never close a position that belongs to the other mode.
        self._conn.execute(
            "UPDATE positions SET status='closed' WHERE position_id=? AND dry_run=?",
            (trade.position_id, int(trade.dry_run)),
        )
        self._conn.commit()

    def flag_trade_invalid(
        self,
        position_id: str,
        *,
        reason: str,
        invalid: bool = True,
    ) -> None:
        self._conn.execute(
            """
            UPDATE closed_trades
            SET invalid=?, invalid_reason=?
            WHERE position_id=?
            """,
            (int(invalid), reason, position_id),
        )
        self._conn.commit()

    def iter_closed_trades(
        self,
        *,
        dry_run: bool | None = None,
        include_invalid: bool = True,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if dry_run is not None:
            clauses.append("dry_run=?")
            params.append(int(dry_run))
        if not include_invalid:
            clauses.append("COALESCE(invalid, 0)=0")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM closed_trades {where} ORDER BY closed_at ASC, position_id ASC",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def fees_paid_sol(
        self,
        bot_id: str | None = None,
        *,
        dry_run: bool,
        include_invalid: bool = False,
    ) -> float:
        clauses = ["dry_run=?"]
        params: list[Any] = [int(dry_run)]
        if bot_id:
            clauses.append("bot_id=?")
            params.append(bot_id)
        if not include_invalid:
            clauses.append("COALESCE(invalid, 0)=0")
        row = self._conn.execute(
            f"""
            SELECT COALESCE(SUM(fees_sol), 0) AS total
            FROM closed_trades
            WHERE {' AND '.join(clauses)}
            """,
            params,
        ).fetchone()
        return float(row["total"] if row else 0.0)

    def load_open_positions(
        self,
        bot_id: str | None = None,
        *,
        dry_run: bool,
    ) -> list[Position]:
        if bot_id:
            rows = self._conn.execute(
                """
                SELECT * FROM positions
                WHERE status='open' AND bot_id=? AND dry_run=?
                ORDER BY opened_at
                """,
                (bot_id, int(dry_run)),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT * FROM positions
                WHERE status='open' AND dry_run=?
                ORDER BY opened_at
                """,
                (int(dry_run),),
            ).fetchall()
        return [self._row_to_position(row) for row in rows]

    def recent_decisions(
        self,
        limit: int = 80,
        *,
        dry_run: bool,
        bot_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if bot_id:
            rows = self._conn.execute(
                """
                SELECT * FROM decisions
                WHERE dry_run=? AND bot_id=?
                ORDER BY id DESC LIMIT ?
                """,
                (int(dry_run), bot_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT * FROM decisions
                WHERE dry_run=?
                ORDER BY id DESC LIMIT ?
                """,
                (int(dry_run), limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def recent_closed_trades(
        self,
        limit: int = 80,
        *,
        dry_run: bool,
        bot_id: str | None = None,
        include_invalid: bool = True,
    ) -> list[dict[str, Any]]:
        clauses = ["dry_run=?"]
        params: list[Any] = [int(dry_run)]
        if bot_id:
            clauses.append("bot_id=?")
            params.append(bot_id)
        if not include_invalid:
            clauses.append("COALESCE(invalid, 0)=0")
        params.append(limit)
        rows = self._conn.execute(
            f"""
            SELECT * FROM closed_trades
            WHERE {' AND '.join(clauses)}
            ORDER BY closed_at DESC LIMIT ?
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def realized_pnl_sol(
        self,
        bot_id: str | None = None,
        *,
        dry_run: bool,
        include_invalid: bool = False,
    ) -> float:
        clauses = ["dry_run=?"]
        params: list[Any] = [int(dry_run)]
        if bot_id:
            clauses.append("bot_id=?")
            params.append(bot_id)
        if not include_invalid:
            clauses.append("COALESCE(invalid, 0)=0")
        row = self._conn.execute(
            f"""
            SELECT COALESCE(SUM(pnl_sol), 0) AS total
            FROM closed_trades
            WHERE {' AND '.join(clauses)}
            """,
            params,
        ).fetchone()
        return float(row["total"] if row else 0.0)

    def closed_pnl_series(
        self,
        bot_id: str | None = None,
        *,
        dry_run: bool,
        include_invalid: bool = False,
    ) -> list[dict[str, Any]]:
        """Full closed-trade P&L series for charts (oldest first)."""
        clauses = ["dry_run=?"]
        params: list[Any] = [int(dry_run)]
        if bot_id:
            clauses.append("bot_id=?")
            params.append(bot_id)
        if not include_invalid:
            clauses.append("COALESCE(invalid, 0)=0")
        rows = self._conn.execute(
            f"""
            SELECT closed_at, pnl_sol
            FROM closed_trades
            WHERE {' AND '.join(clauses)}
            ORDER BY closed_at ASC, position_id ASC
            """,
            params,
        ).fetchall()
        return [
            {"closed_at": row["closed_at"], "pnl_sol": float(row["pnl_sol"] or 0.0)}
            for row in rows
        ]

    def closed_trade_count(
        self,
        bot_id: str | None = None,
        *,
        dry_run: bool,
        include_invalid: bool = False,
    ) -> int:
        clauses = ["dry_run=?"]
        params: list[Any] = [int(dry_run)]
        if bot_id:
            clauses.append("bot_id=?")
            params.append(bot_id)
        if not include_invalid:
            clauses.append("COALESCE(invalid, 0)=0")
        row = self._conn.execute(
            f"""
            SELECT COUNT(*) AS total
            FROM closed_trades
            WHERE {' AND '.join(clauses)}
            """,
            params,
        ).fetchone()
        return int(row["total"] if row else 0)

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
