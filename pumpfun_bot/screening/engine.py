"""Paper-only screening loop: discover → filter → score → simulate entries/exits."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pumpfun_bot.config import ScreeningConfig
from pumpfun_bot.models import iso_now, utc_now
from pumpfun_bot.screening.dexscreener import DexScreenerClient
from pumpfun_bot.screening.exits import evaluate_paper_exit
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
    ) -> None:
        if not config.paper_only:
            raise RuntimeError(
                "El módulo de screening solo puede ejecutarse en paper_only=true"
            )
        self.config = config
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
        )
        self.positions: dict[str, PaperPosition] = {
            pos.position_id: pos for pos in self.store.load_open_positions()
        }
        self._stop = asyncio.Event()
        self._scanned_total = 0
        self._rejected_total = 0

    def request_stop(self) -> None:
        self._stop.set()

    async def run(self, duration_seconds: float | None = None) -> None:
        logger.info(
            "Arrancando PAPER SCREENING (solo simulación). window=%s db=%s",
            self.config.window,
            self.store.path,
        )
        logger.info(
            "PAPER ONLY: no se firman txs, no se usa wallet, no hay trades reales."
        )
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
            if self._owns_http:
                await self.http.close()
            if self._owns_store:
                self.store.close()
            logger.info("Paper screening detenido.")

    async def run_scan_once(self) -> list[CandidateToken]:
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
                self._reject(token, f"score {score:.2f} < mínimo {self.config.scoring.min_score_to_enter:.2f}")
                continue
            if self.store.has_open_mint(token.mint):
                self._reject(token, "ya hay posición paper abierta en este mint")
                continue
            accepted.append(token)

        accepted.sort(key=lambda item: item.score, reverse=True)
        open_slots = max(self.config.max_open_positions - len(self.positions), 0)
        for token in accepted[:open_slots]:
            self._open_position(token)
        if open_slots == 0 and accepted:
            for token in accepted:
                self._reject(token, "límite de posiciones paper alcanzado")
        return accepted[:open_slots]

    async def _monitor_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.poll_open_positions()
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
        # Sequential price polls to respect rate limits.
        for position in list(self.positions.values()):
            price = await self.dex.fetch_price_native_sol(position.mint)
            if price is None or price <= 0:
                logger.warning(
                    "No se pudo cotizar precio paper de %s (%s)",
                    position.symbol,
                    position.mint,
                )
                continue
            position.last_price_sol = price
            position.high_water_price_sol = max(position.high_water_price_sol, price)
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
        price = float(token.price_native_sol)
        tokens = size / price if price > 0 else 0.0
        position = PaperPosition(
            position_id=f"paper-{uuid.uuid4().hex[:12]}",
            mint=token.mint,
            name=token.name,
            symbol=token.symbol,
            entry_sol=size,
            remaining_sol_basis=size,
            token_amount=tokens,
            remaining_token_amount=tokens,
            entry_price_sol=price,
            high_water_price_sol=price,
            opened_at=iso_now(),
            score=token.score,
            last_price_sol=price,
            last_reason="entry",
        )
        fill = PaperTradeFill(
            position_id=position.position_id,
            mint=position.mint,
            name=position.name,
            symbol=position.symbol,
            side="buy",
            amount_sol=size,
            token_amount=tokens,
            price_sol=price,
            reason="paper_entry",
            remaining_open=True,
            score=token.score,
        )
        self.positions[position.position_id] = position
        self.store.upsert_position(position)
        self.store.record_fill(fill)
        logger.info(
            "PAPER BUY %s (%s) score=%.2f size=%.4f SOL price=%.12f mint=%s",
            position.symbol,
            position.name,
            position.score,
            size,
            price,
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
        exit_sol = sell_tokens * price
        pnl_sol = exit_sol - basis
        pnl_pct = ((price - position.entry_price_sol) / position.entry_price_sol) * 100.0
        remaining_open = fraction < 1.0 - 1e-12

        position.remaining_token_amount = max(
            position.remaining_token_amount - sell_tokens, 0.0
        )
        position.remaining_sol_basis = max(position.remaining_sol_basis - basis, 0.0)
        position.realized_pnl_sol += pnl_sol
        position.last_price_sol = price
        position.last_reason = reason
        if reason == "take_profit_partial":
            position.take_profit_taken = True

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
        )
        self.store.record_fill(fill)

        if remaining_open and position.remaining_token_amount > 0:
            self.store.upsert_position(position)
            logger.info(
                "PAPER SELL parcial %s motivo=%s frac=%.2f pnl=%.6f SOL (%.2f%%) mint=%s",
                position.symbol,
                reason,
                fraction,
                pnl_sol,
                pnl_pct,
                position.mint,
            )
            return

        position.status = "closed"
        position.remaining_token_amount = 0.0
        position.remaining_sol_basis = 0.0
        self.store.upsert_position(position, closed_at=iso_now())
        self.positions.pop(position.position_id, None)
        logger.info(
            "PAPER SELL %s motivo=%s exit=%.6f SOL pnl=%.6f SOL (%.2f%%) mint=%s",
            position.symbol,
            reason,
            exit_sol,
            position.realized_pnl_sol,
            pnl_pct,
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
                "avg_pnl=%.2f%% total_pnl=%.6f SOL rechazados=%s escaneados=%s",
                summary.open_positions,
                summary.closed_trades,
                summary.win_rate_pct,
                summary.avg_pnl_pct,
                summary.total_pnl_sol,
                summary.rejected_count,
                summary.scanned_count,
            )
