"""Paper-only screening loop: discover → filter → score → simulate entries/exits."""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from pathlib import Path

from pumpfun_bot.config import ScreeningConfig
from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.models import FeedItem, iso_now, utc_now
from pumpfun_bot.screening.dexscreener import DexScreenerClient, _pair_liquidity_sol
from pumpfun_bot.screening.exits import evaluate_paper_exit
from pumpfun_bot.screening.fees import simulate_paper_buy, simulate_paper_sell
from pumpfun_bot.screening.filters import evaluate_screening_filters
from pumpfun_bot.screening.http import RateLimitedHttp
from pumpfun_bot.screening.jupiter import JupiterTrendingClient
from pumpfun_bot.screening.models import (
    CandidateToken,
    PaperPosition,
    PaperTradeFill,
    Rejection,
)
from pumpfun_bot.screening.scoring import score_candidate
from pumpfun_bot.screening.store import ScreeningStore

logger = logging.getLogger(__name__)


class PaperScreeningEngine:
    """Never signs transactions. Simulated fills only."""

    def __init__(
        self,
        config: ScreeningConfig,
        *,
        store: ScreeningStore | None = None,
        http: RateLimitedHttp | None = None,
        jupiter: JupiterTrendingClient | None = None,
        dexscreener: DexScreenerClient | None = None,
        state: DashboardState | None = None,
        sol_usd_provider=None,
    ) -> None:
        if not config.paper_only:
            raise RuntimeError(
                "El módulo de screening solo puede ejecutarse en paper_only=true"
            )
        self.config = config
        self.state = state
        self.store = store or ScreeningStore(config.sqlite_path)
        self._owns_store = store is None
        self.http = http or RateLimitedHttp(
            timeout_seconds=config.request_timeout_seconds,
            max_retries=config.http_max_retries,
            base_backoff_seconds=config.http_base_backoff_seconds,
        )
        self._owns_http = http is None
        self.jupiter = jupiter or JupiterTrendingClient(
            self.http,
            base_url=config.jupiter_trending_url,
            window=config.window,
        )
        self.dex = dexscreener or DexScreenerClient(
            self.http,
            tokens_url=config.dexscreener_tokens_url,
            batch_size=config.dex_batch_size,
            sol_usd_provider=sol_usd_provider,
        )
        self.positions: dict[str, PaperPosition] = {
            pos.position_id: pos for pos in self.store.load_open_positions()
        }
        self._stop = asyncio.Event()
        self._scanned_total = 0
        self._rejected_total = 0
        self._entries_halted_reason = ""

    def request_stop(self) -> None:
        self._stop.set()

    def kill_switch_active(self) -> str | None:
        env_name = self.config.kill_switch_env or "SCREENING_KILL_SWITCH"
        env_val = (os.environ.get(env_name) or "").strip().lower()
        if env_val in {"1", "true", "yes", "on", "kill"}:
            return f"kill switch env {env_name}={env_val}"
        path = (self.config.kill_switch_file or "").strip()
        if path and Path(path).exists():
            return f"kill switch file {path}"
        return None

    def _exposure_sol(self) -> float:
        # Principal exposure (entry size remaining), not cash-fee-inflated basis.
        return sum(
            (
                pos.entry_sol
                * (
                    pos.remaining_token_amount / pos.token_amount
                    if pos.token_amount > 0
                    else 0.0
                )
            )
            for pos in self.positions.values()
        )

    def _daily_loss_breached(self) -> bool:
        cap = float(self.config.daily_loss_cap_sol or 0.0)
        if cap <= 0:
            return False
        day = utc_now().date().isoformat()
        pnl_today = self.store.realized_pnl_today_sol(day_prefix=day)
        return pnl_today <= -abs(cap)

    async def run(self, duration_seconds: float | None = None) -> None:
        logger.info(
            "Arrancando PAPER SCREENING bot_id=%s window=%s db=%s",
            self.config.bot_id,
            self.config.window,
            self.store.path,
        )
        logger.info(
            "PAPER ONLY: no se firman txs, no se usa wallet, no hay trades reales."
        )
        self._register_dashboard()
        deadline = None
        if duration_seconds is not None and duration_seconds > 0:
            deadline = asyncio.get_running_loop().time() + duration_seconds

        monitor = asyncio.create_task(self._monitor_loop(), name="paper-monitor")
        summary = asyncio.create_task(self._summary_loop(), name="paper-summary")
        try:
            while not self._stop.is_set():
                if deadline is not None and asyncio.get_running_loop().time() >= deadline:
                    logger.info("Duración de paper screening alcanzada; deteniendo.")
                    break
                try:
                    await self.run_scan_once()
                except Exception as exc:  # noqa: BLE001 - keep loop alive
                    logger.exception("Error en ciclo de screening: %s", exc)
                self._refresh_dashboard()
                try:
                    await asyncio.wait_for(
                        self._stop.wait(), timeout=self.config.scan_interval_seconds
                    )
                except asyncio.TimeoutError:
                    pass
        finally:
            self.request_stop()
            monitor.cancel()
            summary.cancel()
            await asyncio.gather(monitor, summary, return_exceptions=True)
            self._write_summary(force_log=True)
            self._refresh_dashboard(status="detenido")
            if self._owns_http:
                await self.http.close()
            if self._owns_store:
                self.store.close()
            logger.info("Paper screening detenido.")

    async def run_scan_once(self) -> list[CandidateToken]:
        kill = self.kill_switch_active()
        if kill:
            self._entries_halted_reason = kill
            logger.warning("Entradas paper bloqueadas: %s", kill)
            return []
        if self._daily_loss_breached():
            self._entries_halted_reason = "daily_loss_cap"
            logger.warning(
                "Entradas paper bloqueadas: pérdida diaria >= %.4f SOL",
                self.config.daily_loss_cap_sol,
            )
            return []
        self._entries_halted_reason = ""

        candidates = await self.jupiter.fetch_pump_candidates()
        self._scanned_total += len(candidates)
        confirmed, missing = await self.dex.confirm_candidates(candidates)
        for token, reason in missing:
            self._reject(token, reason)

        accepted: list[CandidateToken] = []
        for token in confirmed:
            reason = evaluate_screening_filters(token, self.config.filters)
            if reason:
                self._reject(token, reason)
                continue
            score = score_candidate(token, self.config.scoring)
            if score < self.config.scoring.min_score_to_enter:
                self._reject(
                    token,
                    f"score {score:.2f} < mínimo {self.config.scoring.min_score_to_enter:.2f}",
                )
                continue
            if self.store.has_open_mint(token.mint):
                self._reject(token, "ya hay posición paper abierta en este mint")
                continue
            accepted.append(token)

        accepted.sort(key=lambda item: item.score, reverse=True)
        open_slots = max(self.config.max_open_positions - len(self.positions), 0)
        opened: list[CandidateToken] = []
        for token in accepted:
            if open_slots <= 0:
                self._reject(token, "límite de posiciones paper alcanzado")
                continue
            if self._exposure_sol() + self.config.position_size_sol > (
                self.config.max_total_exposure_sol + 1e-12
            ):
                self._reject(token, "exposición paper máxima alcanzada")
                continue
            self._open_position(token)
            opened.append(token)
            open_slots -= 1
        return opened

    async def _monitor_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.poll_open_positions()
                self._refresh_dashboard()
            except Exception as exc:  # noqa: BLE001
                logger.exception("Error monitoreando posiciones paper: %s", exc)
            try:
                await asyncio.wait_for(
                    self._stop.wait(), timeout=self.config.price_poll_seconds
                )
            except asyncio.TimeoutError:
                pass

    async def _summary_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(
                    self._stop.wait(), timeout=self.config.summary_interval_seconds
                )
            except asyncio.TimeoutError:
                self._write_summary(force_log=True)

    async def poll_open_positions(self) -> None:
        if not self.positions:
            return
        for position in list(self.positions.values()):
            price, pair = await self.dex.fetch_price_for_position(
                position.mint,
                pair_address=position.pair_address or None,
            )
            if price is None or price <= 0:
                logger.warning(
                    "No se pudo cotizar precio paper de %s (%s)",
                    position.symbol,
                    position.mint,
                )
                continue
            if pair is not None:
                if not position.pair_address:
                    position.pair_address = str(pair.get("pairAddress") or "")
                liq = _pair_liquidity_sol(pair)
                if liq > 0:
                    position.liquidity_sol = liq
            position.last_price_sol = price
            position.high_water_price_sol = max(position.high_water_price_sol, price)
            self.store.record_price_snapshot(
                position_id=position.position_id,
                mint=position.mint,
                pair_address=position.pair_address,
                price_sol=price,
                liquidity_sol=position.liquidity_sol,
            )
            signal = evaluate_paper_exit(
                position,
                price,
                utc_now(),
                self.config.exits,
            )
            if not signal.should_exit:
                self.store.upsert_position(position)
                continue
            self._apply_exit(position, price, signal.reason, signal.sell_fraction)

    def _open_position(self, token: CandidateToken) -> PaperPosition:
        size = float(self.config.position_size_sol)
        mid = float(token.price_native_sol)
        tokens, exec_price, fees, total_spent = simulate_paper_buy(
            size_sol=size,
            mid_price_sol=mid,
            liquidity_sol=float(token.liquidity_sol or 0.0),
            fees=self.config.paper_fees,
        )
        # Basis includes cash fees so realized P&L is net; exposure still uses size.
        position = PaperPosition(
            position_id=f"paper-{uuid.uuid4().hex[:12]}",
            mint=token.mint,
            name=token.name,
            symbol=token.symbol,
            entry_sol=size,
            remaining_sol_basis=total_spent if total_spent > 0 else size,
            token_amount=tokens,
            remaining_token_amount=tokens,
            entry_price_sol=mid,
            high_water_price_sol=mid,
            opened_at=iso_now(),
            score=token.score,
            last_price_sol=mid,
            last_reason="entry",
            pair_address=token.pair_address,
            quote_mint=token.quote_mint,
            liquidity_sol=float(token.liquidity_sol or 0.0),
            stop_price_sol=0.0,
            fees_paid_sol=fees.total_sol,
            bot_id=self.config.bot_id,
        )
        fill = PaperTradeFill(
            position_id=position.position_id,
            mint=position.mint,
            name=position.name,
            symbol=position.symbol,
            side="buy",
            amount_sol=size,
            token_amount=tokens,
            price_sol=exec_price or mid,
            reason="paper_entry",
            remaining_open=True,
            score=token.score,
            fees_sol=fees.total_sol,
        )
        self.positions[position.position_id] = position
        self.store.upsert_position(position)
        self.store.record_fill(fill)
        self.store.record_price_snapshot(
            position_id=position.position_id,
            mint=position.mint,
            pair_address=position.pair_address,
            price_sol=mid,
            liquidity_sol=position.liquidity_sol,
        )
        self._push_feed(
            mint=position.mint,
            name=position.name,
            symbol=position.symbol,
            action="paper_buy",
            reason=f"score={position.score:.1f} pair={position.pair_address[:8]}",
        )
        logger.info(
            "PAPER BUY %s (%s) score=%.2f size=%.4f SOL mid=%.12f fees=%.6f mint=%s",
            position.symbol,
            position.name,
            position.score,
            size,
            mid,
            fees.total_sol,
            position.mint,
        )
        return position

    def _apply_exit(
        self,
        position: PaperPosition,
        price: float,
        reason: str,
        sell_fraction: float,
    ) -> None:
        fraction = min(max(sell_fraction, 0.0), 1.0)
        if fraction <= 0 or position.remaining_token_amount <= 0:
            return
        sell_tokens = position.remaining_token_amount * fraction
        basis = position.remaining_sol_basis * fraction
        exit_sol, fees = simulate_paper_sell(
            token_amount=sell_tokens,
            mid_price_sol=price,
            liquidity_sol=float(position.liquidity_sol or 0.0),
            fees=self.config.paper_fees,
        )
        pnl_sol = exit_sol - basis
        pnl_pct = ((price - position.entry_price_sol) / position.entry_price_sol) * 100.0
        remaining_open = fraction < 1.0 - 1e-12

        position.remaining_token_amount = max(
            position.remaining_token_amount - sell_tokens, 0.0
        )
        position.remaining_sol_basis = max(position.remaining_sol_basis - basis, 0.0)
        position.realized_pnl_sol += pnl_sol
        position.fees_paid_sol += fees.total_sol
        position.last_price_sol = price
        position.last_reason = reason
        if reason == "take_profit_partial":
            position.take_profit_taken = True
            # Move stop to breakeven (entry mid) for the remainder.
            position.stop_price_sol = position.entry_price_sol

        fill = PaperTradeFill(
            position_id=position.position_id,
            mint=position.mint,
            name=position.name,
            symbol=position.symbol,
            side="sell",
            amount_sol=exit_sol,
            token_amount=sell_tokens,
            price_sol=price,
            reason=reason,
            pnl_sol=pnl_sol,
            pnl_pct=pnl_pct,
            remaining_open=remaining_open,
            score=position.score,
            fees_sol=fees.total_sol,
        )
        self.store.record_fill(fill)
        self._push_feed(
            mint=position.mint,
            name=position.name,
            symbol=position.symbol,
            action="paper_sell",
            reason=f"{reason} pnl={pnl_sol:.6f}",
        )

        if remaining_open and position.remaining_token_amount > 0:
            self.store.upsert_position(position)
            logger.info(
                "PAPER SELL parcial %s motivo=%s frac=%.2f pnl=%.6f SOL fees=%.6f mint=%s",
                position.symbol,
                reason,
                fraction,
                pnl_sol,
                fees.total_sol,
                position.mint,
            )
            return

        position.status = "closed"
        position.remaining_token_amount = 0.0
        position.remaining_sol_basis = 0.0
        self.store.upsert_position(position, closed_at=iso_now())
        self.positions.pop(position.position_id, None)
        logger.info(
            "PAPER SELL %s motivo=%s exit=%.6f SOL pnl=%.6f SOL fees=%.6f mint=%s",
            position.symbol,
            reason,
            exit_sol,
            position.realized_pnl_sol,
            position.fees_paid_sol,
            position.mint,
        )

    def _reject(self, token: CandidateToken, reason: str) -> None:
        self._rejected_total += 1
        rejection = Rejection(
            mint=token.mint,
            name=token.name,
            symbol=token.symbol,
            reason=reason,
            score=token.score,
            liquidity_usd=token.liquidity_usd,
            market_cap_usd=token.market_cap_usd,
        )
        self.store.record_rejection(rejection)
        self._push_feed(
            mint=token.mint,
            name=token.name,
            symbol=token.symbol,
            action="skip",
            reason=reason,
        )
        logger.info(
            "DESCARTADO %s (%s) mint=%s motivo=%s",
            token.symbol,
            token.name,
            token.mint,
            reason,
        )

    def _write_summary(self, *, force_log: bool = False) -> None:
        summary = self.store.build_performance_summary(
            scanned_count=self._scanned_total,
            rejected_count=self._rejected_total,
        )
        self.store.record_summary(summary)
        if force_log:
            logger.info(
                "RESUMEN PAPER abiertas=%s cerradas=%s win_rate=%.1f%% "
                "avg_pnl=%.2f%% total_pnl=%.6f SOL fees=%.6f rechazados=%s escaneados=%s",
                summary.open_positions,
                summary.closed_trades,
                summary.win_rate_pct,
                summary.avg_pnl_pct,
                summary.total_pnl_sol,
                summary.fees_paid_sol,
                summary.rejected_count,
                summary.scanned_count,
            )

    def _push_feed(
        self,
        *,
        mint: str,
        name: str,
        symbol: str,
        action: str,
        reason: str,
    ) -> None:
        if self.state is None:
            return
        self.state.add_feed(
            FeedItem(
                ts=iso_now(),
                bot_id=self.config.bot_id,
                mint=mint,
                name=name,
                symbol=symbol,
                creator="",
                action=action,
                reason=reason,
                market_cap_sol=0.0,
                initial_buy_sol=0.0,
                dry_run=True,
            )
        )

    def _register_dashboard(self) -> None:
        if self.state is None:
            return
        self.state.register_bot(
            {
                "id": self.config.bot_id,
                "name": self.config.bot_name,
                "strategy": "trending_screener",
                "status": "en_ejecucion",
                "dry_run": True,
                "paper_only": True,
                "started_at": iso_now(),
                "source": "jupiter+dexscreener",
                "buy_amount_sol": self.config.position_size_sol,
                "max_open_positions": self.config.max_open_positions,
                "max_total_exposure_sol": self.config.max_total_exposure_sol,
                "take_profit_pct": self.config.exits.take_profit_pct,
                "stop_loss_pct": self.config.exits.stop_loss_pct,
                "max_hold_seconds": self.config.exits.hold_limit_seconds,
                "open_positions": len(self.positions),
                "exposure_sol": self._exposure_sol(),
                "realized_pnl_sol": 0.0,
                "unrealized_pnl_sol": 0.0,
                "total_pnl_sol": 0.0,
                "fees_paid_sol": 0.0,
            }
        )

    def _refresh_dashboard(self, status: str = "en_ejecucion") -> None:
        if self.state is None:
            return
        summary = self.store.build_performance_summary(
            scanned_count=self._scanned_total,
            rejected_count=self._rejected_total,
        )
        unrealized = 0.0
        for pos in self.positions.values():
            if pos.last_price_sol > 0 and pos.remaining_token_amount > 0:
                mark = pos.remaining_token_amount * pos.last_price_sol
                unrealized += mark - pos.remaining_sol_basis
        from pumpfun_bot.models import Position

        dash_positions = []
        for pos in self.positions.values():
            dash_positions.append(
                Position(
                    position_id=pos.position_id,
                    bot_id=pos.bot_id or self.config.bot_id,
                    mint=pos.mint,
                    name=pos.name,
                    symbol=pos.symbol,
                    creator="",
                    entry_sol=pos.entry_sol,
                    token_amount=pos.remaining_token_amount,
                    entry_price_sol=pos.entry_price_sol,
                    opened_at=pos.opened_at,
                    dry_run=True,
                    buy_signature="paper",
                    current_price_sol=pos.last_price_sol,
                    current_value_sol=pos.remaining_token_amount * pos.last_price_sol,
                    unrealized_pnl_sol=(
                        pos.remaining_token_amount * pos.last_price_sol
                        - pos.remaining_sol_basis
                    ),
                    unrealized_pnl_pct=(
                        ((pos.last_price_sol - pos.entry_price_sol) / pos.entry_price_sol)
                        * 100.0
                        if pos.entry_price_sol
                        else 0.0
                    ),
                    status=pos.status,
                )
            )
        self.state.set_bot_positions(self.config.bot_id, dash_positions)
        self.state.update_bot(
            self.config.bot_id,
            status=status if not self._stop.is_set() else "detenido",
            dry_run=True,
            open_positions=len(self.positions),
            exposure_sol=self._exposure_sol(),
            realized_pnl_sol=summary.total_pnl_sol,
            unrealized_pnl_sol=unrealized,
            total_pnl_sol=summary.total_pnl_sol + unrealized,
            fees_paid_sol=summary.fees_paid_sol,
            entries_halted_reason=self._entries_halted_reason,
            updated_at=iso_now(),
        )
