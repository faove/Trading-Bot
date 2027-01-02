"""SQLite persistence for paper screening decisions, fills, and summaries."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from pumpfun_bot.dbutil import connect_sqlite, ensure_columns
from pumpfun_bot.models import iso_now
from pumpfun_bot.screening.models import (
    PaperPosition,
    PaperSummary,
    PaperTradeFill,
    Rejection,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS screening_rejections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    mint TEXT NOT NULL,
    name TEXT,
    symbol TEXT,
    reason TEXT NOT NULL,
    score REAL,
    liquidity_usd REAL,
    market_cap_usd REAL
);

CREATE TABLE IF NOT EXISTS screening_fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    position_id TEXT NOT NULL,
    mint TEXT NOT NULL,
    name TEXT,
    symbol TEXT,
    side TEXT NOT NULL,
    amount_sol REAL NOT NULL,
    token_amount REAL NOT NULL,
    price_sol REAL NOT NULL,
    reason TEXT NOT NULL,
    pnl_sol REAL NOT NULL DEFAULT 0,
    pnl_pct REAL NOT NULL DEFAULT 0,
    remaining_open INTEGER NOT NULL DEFAULT 0,
    score REAL NOT NULL DEFAULT 0,
    fees_sol REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS screening_positions (
    position_id TEXT PRIMARY KEY,
    mint TEXT NOT NULL,
    name TEXT,
    symbol TEXT,
    entry_sol REAL NOT NULL,
    remaining_sol_basis REAL NOT NULL,
    token_amount REAL NOT NULL,
    remaining_token_amount REAL NOT NULL,
    entry_price_sol REAL NOT NULL,
    high_water_price_sol REAL NOT NULL,
    opened_at TEXT NOT NULL,
    score REAL NOT NULL,
    status TEXT NOT NULL,
    take_profit_taken INTEGER NOT NULL DEFAULT 0,
    realized_pnl_sol REAL NOT NULL DEFAULT 0,
    last_price_sol REAL NOT NULL DEFAULT 0,
    last_reason TEXT NOT NULL DEFAULT '',
    closed_at TEXT,
    pair_address TEXT NOT NULL DEFAULT '',
    quote_mint TEXT NOT NULL DEFAULT '',
    liquidity_sol REAL NOT NULL DEFAULT 0,
    stop_price_sol REAL NOT NULL DEFAULT 0,
    fees_paid_sol REAL NOT NULL DEFAULT 0,
    bot_id TEXT NOT NULL DEFAULT 'trending-1'
);

CREATE TABLE IF NOT EXISTS screening_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    open_positions INTEGER NOT NULL,
    closed_trades INTEGER NOT NULL,
    wins INTEGER NOT NULL,
    losses INTEGER NOT NULL,
    win_rate_pct REAL NOT NULL,
    avg_pnl_pct REAL NOT NULL,
    total_pnl_sol REAL NOT NULL,
    rejected_count INTEGER NOT NULL,
    scanned_count INTEGER NOT NULL,
    payload_json TEXT,
    fees_paid_sol REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS screening_price_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    position_id TEXT NOT NULL,
    mint TEXT NOT NULL,
    pair_address TEXT NOT NULL DEFAULT '',
    price_sol REAL NOT NULL,
    liquidity_sol REAL NOT NULL DEFAULT 0
);
"""


class ScreeningStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._conn = connect_sqlite(self.path)
        self._conn.executescript(SCHEMA)
        ensure_columns(
            self._conn,
            "screening_fills",
            {"fees_sol": "REAL NOT NULL DEFAULT 0"},
        )
        ensure_columns(
            self._conn,
            "screening_positions",
            {
                "pair_address": "TEXT NOT NULL DEFAULT ''",
                "quote_mint": "TEXT NOT NULL DEFAULT ''",
                "liquidity_sol": "REAL NOT NULL DEFAULT 0",
                "stop_price_sol": "REAL NOT NULL DEFAULT 0",
                "fees_paid_sol": "REAL NOT NULL DEFAULT 0",
                "bot_id": "TEXT NOT NULL DEFAULT 'trending-1'",
            },
        )
        ensure_columns(
            self._conn,
            "screening_summaries",
            {"fees_paid_sol": "REAL NOT NULL DEFAULT 0"},
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def record_rejection(self, rejection: Rejection) -> None:
        self._conn.execute(
            """
            INSERT INTO screening_rejections (
                ts, mint, name, symbol, reason, score, liquidity_usd, market_cap_usd
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rejection.ts,
                rejection.mint,
                rejection.name,
                rejection.symbol,
                rejection.reason,
                rejection.score,
                rejection.liquidity_usd,
                rejection.market_cap_usd,
            ),
        )
        self._conn.commit()

    def upsert_position(self, position: PaperPosition, *, closed_at: str | None = None) -> None:
        self._conn.execute(
            """
            INSERT INTO screening_positions (
                position_id, mint, name, symbol, entry_sol, remaining_sol_basis,
                token_amount, remaining_token_amount, entry_price_sol,
                high_water_price_sol, opened_at, score, status, take_profit_taken,
                realized_pnl_sol, last_price_sol, last_reason, closed_at,
                pair_address, quote_mint, liquidity_sol, stop_price_sol, fees_paid_sol, bot_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(position_id) DO UPDATE SET
                remaining_sol_basis=excluded.remaining_sol_basis,
                remaining_token_amount=excluded.remaining_token_amount,
                high_water_price_sol=excluded.high_water_price_sol,
                status=excluded.status,
                take_profit_taken=excluded.take_profit_taken,
                realized_pnl_sol=excluded.realized_pnl_sol,
                last_price_sol=excluded.last_price_sol,
                last_reason=excluded.last_reason,
                pair_address=excluded.pair_address,
                quote_mint=excluded.quote_mint,
                liquidity_sol=excluded.liquidity_sol,
                stop_price_sol=excluded.stop_price_sol,
                fees_paid_sol=excluded.fees_paid_sol,
                closed_at=COALESCE(excluded.closed_at, screening_positions.closed_at)
            """,
            (
                position.position_id,
                position.mint,
                position.name,
                position.symbol,
                position.entry_sol,
                position.remaining_sol_basis,
                position.token_amount,
                position.remaining_token_amount,
                position.entry_price_sol,
                position.high_water_price_sol,
                position.opened_at,
                position.score,
                position.status,
                int(position.take_profit_taken),
                position.realized_pnl_sol,
                position.last_price_sol,
                position.last_reason,
                closed_at,
                position.pair_address,
                position.quote_mint,
                position.liquidity_sol,
                position.stop_price_sol,
                position.fees_paid_sol,
                position.bot_id,
            ),
        )
        self._conn.commit()

    def record_fill(self, fill: PaperTradeFill) -> None:
        self._conn.execute(
            """
            INSERT INTO screening_fills (
                ts, position_id, mint, name, symbol, side, amount_sol, token_amount,
                price_sol, reason, pnl_sol, pnl_pct, remaining_open, score, fees_sol
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fill.ts,
                fill.position_id,
                fill.mint,
                fill.name,
                fill.symbol,
                fill.side,
                fill.amount_sol,
                fill.token_amount,
                fill.price_sol,
                fill.reason,
                fill.pnl_sol,
                fill.pnl_pct,
                int(fill.remaining_open),
                fill.score,
                fill.fees_sol,
            ),
        )
        self._conn.commit()

    def record_price_snapshot(
        self,
        *,
        position_id: str,
        mint: str,
        pair_address: str,
        price_sol: float,
        liquidity_sol: float = 0.0,
        ts: str | None = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO screening_price_snapshots (
                ts, position_id, mint, pair_address, price_sol, liquidity_sol
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                ts or iso_now(),
                position_id,
                mint,
                pair_address,
                float(price_sol),
                float(liquidity_sol),
            ),
        )
        self._conn.commit()

    def load_open_positions(self) -> list[PaperPosition]:
        rows = self._conn.execute(
            """
            SELECT * FROM screening_positions
            WHERE status='open'
            ORDER BY opened_at ASC
            """
        ).fetchall()
        return [self._row_to_position(row) for row in rows]

    def has_open_mint(self, mint: str) -> bool:
        row = self._conn.execute(
            """
            SELECT 1 FROM screening_positions
            WHERE mint=? AND status='open'
            LIMIT 1
            """,
            (mint,),
        ).fetchone()
        return row is not None

    def realized_pnl_today_sol(self, *, day_prefix: str) -> float:
        row = self._conn.execute(
            """
            SELECT COALESCE(SUM(pnl_sol), 0) AS total
            FROM screening_fills
            WHERE side='sell' AND ts LIKE ?
            """,
            (f"{day_prefix}%",),
        ).fetchone()
        return float(row["total"] if row else 0.0)

    def fees_paid_sol(self) -> float:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(fees_sol), 0) AS total FROM screening_fills"
        ).fetchone()
        return float(row["total"] if row else 0.0)

    def record_summary(self, summary: PaperSummary) -> None:
        self._conn.execute(
            """
            INSERT INTO screening_summaries (
                ts, open_positions, closed_trades, wins, losses, win_rate_pct,
                avg_pnl_pct, total_pnl_sol, rejected_count, scanned_count,
                payload_json, fees_paid_sol
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                summary.ts,
                summary.open_positions,
                summary.closed_trades,
                summary.wins,
                summary.losses,
                summary.win_rate_pct,
                summary.avg_pnl_pct,
                summary.total_pnl_sol,
                summary.rejected_count,
                summary.scanned_count,
                json.dumps(summary.to_dict(), ensure_ascii=False),
                summary.fees_paid_sol,
            ),
        )
        self._conn.commit()

    def build_performance_summary(
        self,
        *,
        scanned_count: int = 0,
        rejected_count: int | None = None,
    ) -> PaperSummary:
        open_count = self._conn.execute(
            "SELECT COUNT(*) AS n FROM screening_positions WHERE status='open'"
        ).fetchone()["n"]
        # Net P&L includes partial take-profits; win rate uses fully closed positions.
        total_pnl = float(
            self._conn.execute(
                """
                SELECT COALESCE(SUM(pnl_sol), 0) AS total
                FROM screening_fills
                WHERE side='sell'
                """
            ).fetchone()["total"]
        )
        closed_rows = self._conn.execute(
            """
            SELECT realized_pnl_sol FROM screening_positions
            WHERE status='closed'
            """
        ).fetchall()
        pnls = [float(row["realized_pnl_sol"] or 0.0) for row in closed_rows]
        pct_rows = self._conn.execute(
            """
            SELECT pnl_pct FROM screening_fills
            WHERE side='sell' AND remaining_open=0
            """
        ).fetchall()
        pcts = [float(row["pnl_pct"] or 0.0) for row in pct_rows]
        wins = sum(1 for value in pnls if value > 0)
        losses = sum(1 for value in pnls if value <= 0)
        closed = len(pnls)
        win_rate = (wins / closed * 100.0) if closed else 0.0
        avg_pct = (sum(pcts) / closed) if closed else 0.0
        if rejected_count is None:
            rejected_count = int(
                self._conn.execute(
                    "SELECT COUNT(*) AS n FROM screening_rejections"
                ).fetchone()["n"]
            )
        return PaperSummary(
            ts=iso_now(),
            open_positions=int(open_count),
            closed_trades=closed,
            wins=wins,
            losses=losses,
            win_rate_pct=round(win_rate, 2),
            avg_pnl_pct=round(avg_pct, 4),
            total_pnl_sol=round(total_pnl, 8),
            fees_paid_sol=round(self.fees_paid_sol(), 8),
            rejected_count=int(rejected_count),
            scanned_count=int(scanned_count),
        )

    def recent_rejections(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM screening_rejections
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def recent_fills(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM screening_fills
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _row_to_position(row: sqlite3.Row) -> PaperPosition:
        keys = set(row.keys())
        return PaperPosition(
            position_id=row["position_id"],
            mint=row["mint"],
            name=row["name"] or "",
            symbol=row["symbol"] or "",
            entry_sol=float(row["entry_sol"]),
            remaining_sol_basis=float(row["remaining_sol_basis"]),
            token_amount=float(row["token_amount"]),
            remaining_token_amount=float(row["remaining_token_amount"]),
            entry_price_sol=float(row["entry_price_sol"]),
            high_water_price_sol=float(row["high_water_price_sol"]),
            opened_at=row["opened_at"],
            score=float(row["score"]),
            status=row["status"],
            take_profit_taken=bool(row["take_profit_taken"]),
            realized_pnl_sol=float(row["realized_pnl_sol"] or 0.0),
            last_price_sol=float(row["last_price_sol"] or 0.0),
            last_reason=row["last_reason"] or "",
            pair_address=str(row["pair_address"] if "pair_address" in keys else "") or "",
            quote_mint=str(row["quote_mint"] if "quote_mint" in keys else "") or "",
            liquidity_sol=float(row["liquidity_sol"] if "liquidity_sol" in keys else 0.0 or 0.0),
            stop_price_sol=float(row["stop_price_sol"] if "stop_price_sol" in keys else 0.0 or 0.0),
            fees_paid_sol=float(row["fees_paid_sol"] if "fees_paid_sol" in keys else 0.0 or 0.0),
            bot_id=str(row["bot_id"] if "bot_id" in keys else "trending-1") or "trending-1",
        )
