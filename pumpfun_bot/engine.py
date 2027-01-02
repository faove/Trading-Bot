"""Main bot loop: watch launches, decide, simulate or trade, and manage exits."""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import datetime, timezone

import aiohttp

from pumpfun_bot import messages
from pumpfun_bot.config import AppConfig
from pumpfun_bot.curve import bonding_curve_pda
from pumpfun_bot.dashboard.server import DashboardServer
from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.execution.dry_run import DryRunExecutor
from pumpfun_bot.execution.live import LiveExecutor
from pumpfun_bot.exits import evaluate_exit, parse_ts, pnl_pct, price_pnl_pct
from pumpfun_bot.fees import market_exit_value_sol
from pumpfun_bot.history import TradeHistory, resolve_sqlite_path
from pumpfun_bot.models import ClosedTrade, FeedItem, NewToken, Position, iso_now, utc_now
from pumpfun_bot.pricing import CurvePricer
from pumpfun_bot.risk import current_exposure_sol
from pumpfun_bot.rpc import SolanaRpc
from pumpfun_bot.secrets import SecretError, load_trading_keypair
from pumpfun_bot.sol_usdt import SolUsdtPriceFeed
from pumpfun_bot.sources.normalize import verify_bonding_curve_for_mint
from pumpfun_bot.sources.pumpportal import PumpPortalSource
from pumpfun_bot.sources.replay import ReplaySource
from pumpfun_bot.sources.solana_logs import SolanaLogsSource
from pumpfun_bot.strategies import build_strategy
from pumpfun_bot.strategies.base import StrategyContext

logger = logging.getLogger(__name__)


class TradingEngine:
    def __init__(
        self,
        config: AppConfig,
        state: DashboardState | None = None,
        history: TradeHistory | None = None,
        pricer: CurvePricer | None = None,
        executor=None,
        source=None,
        sol_price_feed: SolUsdtPriceFeed | None = None,
    ) -> None:
        self.config = config
        self.state = state or DashboardState()
        if history is None:
            history_path = resolve_sqlite_path(config.history.sqlite_path, config.dry_run)
            self.history = TradeHistory(str(history_path))
            self._owns_history = True
        else:
            self.history = history
            self._owns_history = False
        self.strategy = build_strategy(config.bot.strategy)
        self.positions: dict[str, Position] = {}
        self._sl_streak: dict[str, int] = {}
        self._stop = asyncio.Event()
        self._session: aiohttp.ClientSession | None = None
        self._rpc: SolanaRpc | None = None
        self.pricer = pricer
        self.executor = executor
        self.source = source
        self.sol_price_feed = sol_price_feed
        self._owns_sol_price_feed = sol_price_feed is None
        self.dashboard: DashboardServer | None = None
        self.started_at = iso_now()
        self._screening_engine = None

    def request_stop(self) -> None:
        self._stop.set()
        source = self.source
        if source is not None and hasattr(source, "stop"):
            source.stop()
        if self._screening_engine is not None:
            self._screening_engine.request_stop()

    async def run(self, duration_seconds: float | None = None) -> None:
        self._register_bot(status="arrancando")
        logger.info(
            messages.STARTING.format(
                bot_name=self.config.bot.name,
                bot_id=self.config.bot.id,
                strategy=self.config.bot.strategy,
            )
        )
        if self.config.dry_run:
            logger.info(messages.DRY_RUN_ON)
        else:
            logger.warning(messages.DRY_RUN_OFF)

        await self._setup_runtime()
        self._restore_positions()
        if not self.config.dry_run and self.config.trading.reconcile_wallet_on_start:
            await self._reconcile_live_positions()
        await self._sweep_stuck_positions_on_startup()
        self._refresh_dashboard()

        if self.config.dashboard.enabled and self.dashboard is None:
            self.dashboard = DashboardServer(
                self.state,
                self.config.dashboard.host,
                self.config.dashboard.port,
                basic_auth_user=self.config.dashboard.basic_auth_user,
                basic_auth_password_hash=self.config.dashboard.basic_auth_password_hash,
            )
            await self.dashboard.start()
            logger.info(messages.DASHBOARD_READY.format(url=self.dashboard.url))
            if self.config.dashboard.basic_auth_user:
                logger.info("Auth básica del panel activada (excluye /api/health).")
            if self.config.dashboard.host not in {"127.0.0.1", "localhost", "::1"}:
                logger.warning(
                    messages.DASHBOARD_PUBLIC_WARN.format(host=self.config.dashboard.host)
                )

        self._register_bot(status="en_ejecucion")
        self._refresh_dashboard()
        await self._refresh_sol_price()
        monitor = asyncio.create_task(self._monitor_positions(), name="position-monitor")
        price_task = asyncio.create_task(self._sol_price_loop(), name="sol-usdt-price")
        screening_task = asyncio.create_task(
            self._run_screening_sidecar(), name="paper-screening"
        )
        stopper = None
        if duration_seconds and duration_seconds > 0:
            stopper = asyncio.create_task(self._stop_after(duration_seconds), name="duration-stop")

        event_iter = self.source.events()
        pending_next: asyncio.Task | None = asyncio.create_task(event_iter.__anext__())
        source_exhausted = False
        try:
            while not self._stop.is_set():
                if source_exhausted or pending_next is None:
                    # Keep the monitor and dashboard alive after a finite replay.
                    await asyncio.sleep(0.2)
                    continue
                done, _pending = await asyncio.wait({pending_next}, timeout=0.4)
                if pending_next not in done:
                    continue
                try:
                    token = pending_next.result()
                except StopAsyncIteration:
                    source_exhausted = True
                    pending_next = None
                    continue
                await self.handle_token(token)
                pending_next = asyncio.create_task(event_iter.__anext__())
        finally:
            if pending_next is not None and not pending_next.done():
                pending_next.cancel()
                await asyncio.gather(pending_next, return_exceptions=True)
            await event_iter.aclose()
            self.request_stop()
            if self._screening_engine is not None:
                self._screening_engine.request_stop()
            monitor.cancel()
            price_task.cancel()
            screening_task.cancel()
            if stopper is not None:
                stopper.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
            await asyncio.gather(price_task, return_exceptions=True)
            await asyncio.gather(screening_task, return_exceptions=True)
            if stopper is not None:
                await asyncio.gather(stopper, return_exceptions=True)
            await self._shutdown()

    async def handle_token(self, token: NewToken) -> None:
        logger.info(
            messages.TOKEN_DETECTED.format(
                name=token.name or "?",
                symbol=token.symbol or "?",
                mint=token.mint,
                creator=token.creator or "?",
                market_cap_sol=token.market_cap_sol,
                initial_buy_sol=token.initial_buy_sol,
            )
        )
        context = StrategyContext(
            config=self.config,
            open_positions=list(self.positions.values()),
        )
        decision = self.strategy.decide(token, context)
        feed_item = self.history.record_decision(self.config.bot.id, decision, self.config.dry_run)
        self.state.add_feed(feed_item)

        if decision.action != "buy":
            logger.info(
                messages.SKIP.format(
                    symbol=token.symbol or "?",
                    mint=token.mint,
                    reason=decision.reason,
                )
            )
            self._refresh_dashboard()
            return

        await self._open_position(token, decision.amount_sol)
        self._refresh_dashboard()

    async def _open_position(self, token: NewToken, amount_sol: float) -> None:
        expected_curve = bonding_curve_pda(token.mint)
        if token.bonding_curve and not verify_bonding_curve_for_mint(
            token.mint, token.bonding_curve
        ):
            reason = (
                f"bonding_curve no coincide con PDA del mint "
                f"({token.bonding_curve} != {expected_curve})"
            )
            logger.warning(
                messages.SKIP.format(
                    symbol=token.symbol or "?",
                    mint=token.mint,
                    reason=reason,
                )
            )
            self._record_action_feed(token=token, action="skip", reason=reason)
            return
        if not token.bonding_curve:
            token.bonding_curve = expected_curve

        quote = None
        if self.pricer is not None:
            try:
                quote = await self.pricer.quote_token(token)
            except Exception as exc:
                logger.warning(messages.PRICE_FAIL.format(mint=token.mint, reason=str(exc)))
        if quote is None or not getattr(quote, "pricing_trusted", True) or quote.complete:
            reason = (
                (quote.reject_reason if quote is not None else "")
                or "sin cotización confiable de la curva (no se abre posición)"
            )
            logger.warning(
                messages.SKIP.format(
                    symbol=token.symbol or "?",
                    mint=token.mint,
                    reason=reason,
                )
            )
            self._record_action_feed(token=token, action="skip", reason=reason)
            return
        try:
            fill = await self.executor.buy(token, amount_sol, quote)
        except Exception as exc:
            reason = str(exc)
            logger.error(
                messages.BUY_FAIL.format(
                    symbol=token.symbol or "?",
                    mint=token.mint,
                    reason=reason,
                )
            )
            self._record_action_feed(
                token=token,
                action="buy_fail",
                reason=reason,
            )
            return

        # Exposure / SL use buy principal and market spot — fees stay on the fill.
        entry_sol = float(amount_sol)
        if quote is not None and quote.price_sol > 0:
            entry_price = float(quote.price_sol)
        elif fill.token_amount > 0:
            entry_price = entry_sol / float(fill.token_amount)
        else:
            entry_price = float(fill.price_sol)
        position = Position(
            position_id=uuid.uuid4().hex,
            bot_id=self.config.bot.id,
            mint=token.mint,
            name=token.name,
            symbol=token.symbol,
            creator=token.creator,
            entry_sol=entry_sol,
            token_amount=fill.token_amount,
            entry_price_sol=entry_price,
            opened_at=fill.ts,
            dry_run=fill.dry_run,
            buy_signature=fill.signature,
            current_price_sol=entry_price,
            current_value_sol=entry_sol,
        )
        self.positions[position.position_id] = position
        self._sl_streak[position.position_id] = 0
        self.history.record_fill(self.config.bot.id, position.position_id, fill)
        self.history.upsert_position(position)
        if fill.dry_run:
            logger.info(
                messages.BUY_SIM.format(
                    amount_sol=entry_sol,
                    symbol=token.symbol or "?",
                    mint=token.mint,
                    token_amount=fill.token_amount,
                )
            )
        else:
            logger.info(
                messages.BUY_LIVE.format(
                    amount_sol=entry_sol,
                    symbol=token.symbol or "?",
                    mint=token.mint,
                    signature=fill.signature,
                    estimated=fill.estimated,
                )
            )

    async def _monitor_positions(self) -> None:
        interval = max(self.config.trading.poll_interval_seconds, 0.2)
        while not self._stop.is_set():
            try:
                await self._mark_and_exit()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Error al vigilar posiciones: %s", exc)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue

    async def _mark_and_exit(self) -> None:
        now = datetime.now(timezone.utc)
        for position in list(self.positions.values()):
            quote = None
            if self.pricer is not None:
                try:
                    quote = await self.pricer.quote_mint(position.mint)
                except Exception as exc:
                    logger.warning(messages.PRICE_FAIL.format(mint=position.mint, reason=str(exc)))
            is_complete = bool(quote is not None and quote.complete)
            trusted_quote = (
                quote if quote is not None and quote.pricing_trusted and not quote.complete else None
            )
            if trusted_quote is not None:
                market_value = market_exit_value_sol(
                    trusted_quote,
                    position.token_amount,
                    protocol_fee_bps=self.config.fees.pump_protocol_fee_bps,
                )
                spot = float(trusted_quote.price_sol)
                if spot > 0:
                    position.current_price_sol = spot
                elif position.token_amount > 0 and market_value > 0:
                    position.current_price_sol = market_value / position.token_amount
                if position.entry_price_sol > 0 and position.current_price_sol > 0:
                    position.unrealized_pnl_pct = price_pnl_pct(
                        position.entry_price_sol, position.current_price_sol
                    )
                    position.unrealized_pnl_sol = (
                        position.entry_sol * position.unrealized_pnl_pct / 100.0
                    )
                    position.current_value_sol = position.entry_sol + position.unrealized_pnl_sol
                elif market_value > 0:
                    position.current_value_sol = market_value
                    position.unrealized_pnl_sol = market_value - position.entry_sol
                    position.unrealized_pnl_pct = pnl_pct(position.entry_sol, market_value)
                position.last_trusted_value_sol = float(position.current_value_sol)
                position.last_trusted_price_sol = float(position.current_price_sol)
                if position.status == "stuck":
                    position.status = "open"

            held_seconds = self._held_seconds(position, now)
            if self._sell_in_backoff(position, now):
                continue

            pending_sell_retry = position.sell_attempts > 0 and bool(position.last_sell_error)
            if is_complete:
                await self._close_position(
                    position,
                    "curva_completa",
                    quote,
                    pool="auto",
                )
                continue

            unquotable = trusted_quote is None and not is_complete
            if unquotable and held_seconds >= self.config.trading.max_hold_seconds:
                await self._force_close_unquoted(position, reason="sin_cotizacion")
                continue

            streak = int(self._sl_streak.get(position.position_id, 0))
            signal = evaluate_exit(
                position,
                position.current_value_sol or position.entry_sol,
                now,
                self.config.trading,
                curve_complete=False,
                current_price_sol=(
                    position.current_price_sol if trusted_quote is not None else None
                ),
                sl_streak=streak,
            )
            if (
                trusted_quote is not None
                and position.entry_price_sol > 0
                and position.current_price_sol > 0
                and price_pnl_pct(position.entry_price_sol, position.current_price_sol)
                <= -abs(self.config.trading.stop_loss_pct)
            ):
                self._sl_streak[position.position_id] = streak + 1
            else:
                self._sl_streak[position.position_id] = 0

            if signal.should_exit or pending_sell_retry:
                if trusted_quote is None and not pending_sell_retry:
                    continue
                exit_reason = signal.reason if signal.should_exit else "reintento_venta"
                pool = "auto" if position.status == "stuck" else None
                await self._close_position(
                    position,
                    exit_reason,
                    trusted_quote or quote,
                    pool=pool,
                )
        self._refresh_dashboard()

    def _held_seconds(self, position: Position, now: datetime) -> float:
        try:
            opened = parse_ts(position.opened_at)
        except ValueError:
            return 0.0
        return max((now - opened).total_seconds(), 0.0)

    def _exit_sol_for_unquoted(self, position: Position) -> float:
        """Last trustworthy MTM, else 0 (-100%) when never quoted."""
        if position.last_trusted_value_sol is not None:
            return float(position.last_trusted_value_sol)
        return 0.0

    async def _force_close_unquoted(self, position: Position, reason: str = "sin_cotizacion") -> None:
        """Dry-run: book a loss at last trusted value (or -100%). Live: attempt sell / mark stuck."""
        if not position.dry_run:
            await self._close_position(position, reason, None, pool="auto")
            if position.position_id in self.positions:
                position.status = "stuck"
                self.history.upsert_position(position)
                self._record_position_feed(
                    position,
                    action="stuck",
                    reason=f"venta fallida; posición retenida ({reason})",
                )
                logger.error(
                    "Posición STUCK en vivo %s (%s): no se pudo vender; se sigue reintentando",
                    position.symbol or "?",
                    position.mint,
                )
            return

        exit_sol = self._exit_sol_for_unquoted(position)
        pnl_sol = exit_sol - position.entry_sol
        pnl_percent = pnl_pct(position.entry_sol, exit_sol) if position.entry_sol else -100.0
        trade = ClosedTrade(
            position_id=position.position_id,
            bot_id=position.bot_id,
            mint=position.mint,
            name=position.name,
            symbol=position.symbol,
            entry_sol=position.entry_sol,
            exit_sol=exit_sol,
            token_amount=position.token_amount,
            pnl_sol=pnl_sol,
            pnl_pct=pnl_percent,
            exit_reason=reason,
            opened_at=position.opened_at,
            closed_at=iso_now(),
            dry_run=True,
            buy_signature=position.buy_signature,
            sell_signature="",
            fees_sol=0.0,
        )
        self.history.record_closed_trade(trade)
        self.state.add_trade(trade)
        self.state.append_pnl_point(trade.closed_at, trade.pnl_sol)
        self.positions.pop(position.position_id, None)
        self._sl_streak.pop(position.position_id, None)
        logger.warning(
            "Cierre forzado %s (%s): %s | exit=%.6f pnl=%.6f (%.2f%%)",
            position.symbol or "?",
            position.mint,
            reason,
            exit_sol,
            pnl_sol,
            pnl_percent,
        )
        self._record_position_feed(position, action="force_close", reason=reason)

    async def _sweep_stuck_positions_on_startup(self) -> None:
        """On boot, resolve open positions that are past max_hold and unquotable/complete."""
        now = datetime.now(timezone.utc)
        for position in list(self.positions.values()):
            held = self._held_seconds(position, now)
            quote = None
            if self.pricer is not None:
                try:
                    quote = await self.pricer.quote_mint(position.mint)
                except Exception as exc:
                    logger.warning(
                        messages.PRICE_FAIL.format(mint=position.mint, reason=str(exc))
                    )
            if quote is not None and quote.complete:
                await self._close_position(position, "curva_completa", quote, pool="auto")
                continue
            trusted = quote is not None and quote.pricing_trusted and not quote.complete
            if held >= self.config.trading.max_hold_seconds and not trusted:
                await self._force_close_unquoted(position, reason="sin_cotizacion")

    def _sell_in_backoff(self, position: Position, now: datetime) -> bool:
        if not position.next_sell_after:
            return False
        try:
            text = position.next_sell_after.replace("Z", "+00:00")
            ready_at = datetime.fromisoformat(text)
            if ready_at.tzinfo is None:
                ready_at = ready_at.replace(tzinfo=timezone.utc)
        except ValueError:
            return False
        return now < ready_at

    def _schedule_sell_retry(self, position: Position, reason: str) -> None:
        position.sell_attempts = int(position.sell_attempts or 0) + 1
        position.last_sell_error = reason
        base = max(float(self.config.trading.sell_retry_base_seconds), 1.0)
        cap = max(float(self.config.trading.sell_retry_max_seconds), base)
        delay = min(cap, base * (2 ** max(position.sell_attempts - 1, 0)))
        ready = utc_now().timestamp() + delay
        position.next_sell_after = datetime.fromtimestamp(ready, tz=timezone.utc).isoformat()
        logger.error(
            messages.SELL_RETRY.format(
                symbol=position.symbol or "?",
                mint=position.mint,
                retry_in=delay,
                attempt=position.sell_attempts,
                reason=reason,
            )
        )
        self._record_position_feed(
            position,
            action="sell_fail",
            reason=f"reintento en {delay:.0f}s: {reason}",
        )

    async def _close_position(
        self,
        position: Position,
        reason: str,
        quote,
        *,
        pool: str | None = None,
    ) -> None:
        # Dry-run complete/unquoted without usable reserves: book last trusted / 0.
        if (
            position.dry_run
            and (
                quote is None
                or (
                    not getattr(quote, "pricing_trusted", False)
                    and not getattr(quote, "complete", False)
                )
                or (
                    getattr(quote, "complete", False)
                    and float(getattr(quote, "virtual_sol_reserves", 0) or 0) <= 0
                )
            )
        ):
            exit_sol = self._exit_sol_for_unquoted(position)
            pnl_sol = exit_sol - position.entry_sol
            pnl_percent = pnl_pct(position.entry_sol, exit_sol) if position.entry_sol else -100.0
            trade = ClosedTrade(
                position_id=position.position_id,
                bot_id=position.bot_id,
                mint=position.mint,
                name=position.name,
                symbol=position.symbol,
                entry_sol=position.entry_sol,
                exit_sol=exit_sol,
                token_amount=position.token_amount,
                pnl_sol=pnl_sol,
                pnl_pct=pnl_percent,
                exit_reason=reason,
                opened_at=position.opened_at,
                closed_at=iso_now(),
                dry_run=True,
                buy_signature=position.buy_signature,
                sell_signature="",
                fees_sol=0.0,
            )
            self.history.record_closed_trade(trade)
            self.state.add_trade(trade)
            self.state.append_pnl_point(trade.closed_at, trade.pnl_sol)
            self.positions.pop(position.position_id, None)
            self._sl_streak.pop(position.position_id, None)
            logger.warning(
                "Cierre dry_run sin fill %s (%s): %s | exit=%.6f pnl=%.6f (%.2f%%)",
                position.symbol or "?",
                position.mint,
                reason,
                exit_sol,
                pnl_sol,
                pnl_percent,
            )
            return

        try:
            fill = await self.executor.sell(position, quote, pool=pool)
        except TypeError:
            # Older executor stubs in tests may not accept pool=.
            try:
                fill = await self.executor.sell(position, quote)
            except Exception as exc:
                fail_reason = str(exc)
                logger.error(
                    messages.SELL_FAIL.format(
                        symbol=position.symbol or "?",
                        mint=position.mint,
                        reason=fail_reason,
                    )
                )
                self._schedule_sell_retry(position, fail_reason)
                return
        except Exception as exc:
            fail_reason = str(exc)
            logger.error(
                messages.SELL_FAIL.format(
                    symbol=position.symbol or "?",
                    mint=position.mint,
                    reason=fail_reason,
                )
            )
            self._schedule_sell_retry(position, fail_reason)
            return
        position.sell_attempts = 0
        position.next_sell_after = ""
        position.last_sell_error = ""
        position.status = "open"
        fees_sol = float(fill.fee_sol or 0.0)
        pnl_sol = fill.amount_sol - position.entry_sol
        pnl_percent = pnl_pct(position.entry_sol, fill.amount_sol)
        if reason == "take_profit" and pnl_sol < 0:
            market_pct = 0.0
            if position.entry_price_sol > 0 and position.current_price_sol > 0:
                market_pct = price_pnl_pct(position.entry_price_sol, position.current_price_sol)
            logger.warning(
                "take_profit con P&L realizado negativo %s (%s): "
                "market_pnl=%.2f%% realized=%.6f SOL (fees=%.6f) — fees > ganancia de mercado",
                position.symbol or "?",
                position.mint,
                market_pct,
                pnl_sol,
                fees_sol,
            )
        trade = ClosedTrade(
            position_id=position.position_id,
            bot_id=position.bot_id,
            mint=position.mint,
            name=position.name,
            symbol=position.symbol,
            entry_sol=position.entry_sol,
            exit_sol=fill.amount_sol,
            token_amount=fill.token_amount or position.token_amount,
            pnl_sol=pnl_sol,
            pnl_pct=pnl_percent,
            exit_reason=reason,
            opened_at=position.opened_at,
            closed_at=fill.ts,
            dry_run=fill.dry_run,
            buy_signature=position.buy_signature,
            sell_signature=fill.signature,
            fees_sol=fees_sol,
        )
        self.history.record_fill(self.config.bot.id, position.position_id, fill)
        self.history.record_closed_trade(trade)
        self.state.add_trade(trade)
        self.state.append_pnl_point(trade.closed_at, trade.pnl_sol)
        self.positions.pop(position.position_id, None)
        self._sl_streak.pop(position.position_id, None)
        if fill.dry_run:
            logger.info(
                messages.SELL_SIM.format(
                    symbol=position.symbol or "?",
                    mint=position.mint,
                    reason=reason,
                    exit_sol=fill.amount_sol,
                    pnl_sol=pnl_sol,
                    pnl_pct=pnl_percent,
                )
            )
        else:
            logger.info(
                messages.SELL_LIVE.format(
                    symbol=position.symbol or "?",
                    mint=position.mint,
                    reason=reason,
                    signature=fill.signature,
                    pnl_sol=pnl_sol,
                    pnl_pct=pnl_percent,
                    estimated=fill.estimated,
                )
            )

    async def _setup_runtime(self) -> None:
        if self._session is None:
            self._session = aiohttp.ClientSession()
        if self._rpc is None:
            self._rpc = SolanaRpc(self.config.source.rpc_url, session=self._session)
        if self.pricer is None:
            self.pricer = CurvePricer(self._rpc, pricing=self.config.pricing)
        if self.sol_price_feed is None:
            self.sol_price_feed = SolUsdtPriceFeed(
                session=self._session,
                refresh_seconds=self.config.dashboard.sol_price_refresh_seconds,
            )
            self._owns_sol_price_feed = True
        if self.executor is None:
            if self.config.dry_run:
                self.executor = DryRunExecutor(
                    trading=self.config.trading,
                    fees=self.config.fees,
                )
            else:
                confirm = (os.environ.get("LIVE_TRADING_CONFIRM") or "").strip().lower()
                if confirm != "yes":
                    raise SystemExit(
                        "LIVE_TRADING_CONFIRM=yes es obligatorio cuando dry_run=false. "
                        "Sin esa confirmación explícita el bot no opera con dinero real."
                    )
                try:
                    keypair = load_trading_keypair()
                except SecretError as exc:
                    if "missing" in str(exc):
                        raise SystemExit(messages.KEY_MISSING) from exc
                    raise SystemExit(messages.KEY_INVALID) from exc
                logger.info(messages.KEY_LOADED)
                logger.info(messages.LIVE_WALLET.format(pubkey=str(keypair.pubkey())))
                self.executor = LiveExecutor(
                    keypair=keypair,
                    rpc=self._rpc,
                    trading=self.config.trading,
                    session=self._session,
                )
        if self.source is None:
            self.source = self._build_source()

    def _build_source(self):
        kind = self.config.source.kind
        if kind == "replay":
            return ReplaySource(
                self.config.source.replay_path,
                delay_seconds=self.config.source.replay_delay_seconds,
            )
        if kind == "solana_logs":
            return SolanaLogsSource(
                self.config.source.rpc_ws_url,
                reconnect_seconds=self.config.source.reconnect_seconds,
            )
        return PumpPortalSource(
            self.config.source.pumpportal_ws_url,
            reconnect_seconds=self.config.source.reconnect_seconds,
        )

    def _restore_positions(self) -> None:
        mode = self.config.dry_run
        restored = self.history.load_open_positions(self.config.bot.id, dry_run=mode)
        for position in restored:
            # Never manage positions from the opposite trading mode.
            if bool(position.dry_run) != bool(mode):
                continue
            self.positions[position.position_id] = position
        trades = self.history.recent_closed_trades(dry_run=mode, bot_id=self.config.bot.id)
        self.state.load_trades(trades)
        pnl_history = self.history.closed_pnl_series(self.config.bot.id, dry_run=mode)
        closed_count = self.history.closed_trade_count(self.config.bot.id, dry_run=mode)
        self.state.set_pnl_history(pnl_history, closed_count=closed_count)
        for row in reversed(
            self.history.recent_decisions(dry_run=mode, bot_id=self.config.bot.id)
        ):
            self.state.add_feed(
                FeedItem(
                    ts=row["ts"],
                    bot_id=row["bot_id"],
                    mint=row["mint"],
                    name=row["name"] or "",
                    symbol=row["symbol"] or "",
                    creator=row["creator"] or "",
                    action=row["action"],
                    reason=row["reason"] or "",
                    market_cap_sol=float(row["market_cap_sol"] or 0.0),
                    initial_buy_sol=float(row["initial_buy_sol"] or 0.0),
                    dry_run=bool(row["dry_run"]),
                )
            )

    def _record_action_feed(self, *, token: NewToken, action: str, reason: str) -> None:
        item = FeedItem(
            ts=iso_now(),
            bot_id=self.config.bot.id,
            mint=token.mint,
            name=token.name,
            symbol=token.symbol,
            creator=token.creator,
            action=action,
            reason=reason,
            market_cap_sol=token.market_cap_sol,
            initial_buy_sol=token.initial_buy_sol,
            dry_run=self.config.dry_run,
        )
        self.history.record_feed(item)
        self.state.add_feed(item)

    def _record_position_feed(self, position: Position, *, action: str, reason: str) -> None:
        item = FeedItem(
            ts=iso_now(),
            bot_id=position.bot_id,
            mint=position.mint,
            name=position.name,
            symbol=position.symbol,
            creator=position.creator,
            action=action,
            reason=reason,
            market_cap_sol=0.0,
            initial_buy_sol=0.0,
            dry_run=position.dry_run,
        )
        self.history.record_feed(item)
        self.state.add_feed(item)

    async def _reconcile_live_positions(self) -> None:
        """Align restored live positions with wallet token balances."""
        if self.config.dry_run or self._rpc is None or self.executor is None:
            return
        wallet = getattr(self.executor, "public_key", None)
        if not wallet:
            return
        for position in list(self.positions.values()):
            if position.dry_run:
                continue
            try:
                balance = await self._rpc.get_token_balance_ui(str(wallet), position.mint)
            except Exception as exc:
                logger.warning(
                    "No se pudo reconciliar %s (%s): %s",
                    position.symbol or "?",
                    position.mint,
                    exc,
                )
                continue
            if balance is None or balance <= 0:
                logger.warning(
                    messages.RECONCILE_ZERO.format(
                        symbol=position.symbol or "?",
                        mint=position.mint,
                    )
                )
                self._record_position_feed(
                    position,
                    action="reconcile",
                    reason="saldo on-chain 0; posición local cerrada sin venta",
                )
                closed = ClosedTrade(
                    position_id=position.position_id,
                    bot_id=position.bot_id,
                    mint=position.mint,
                    name=position.name,
                    symbol=position.symbol,
                    entry_sol=position.entry_sol,
                    exit_sol=0.0,
                    token_amount=position.token_amount,
                    pnl_sol=-position.entry_sol,
                    pnl_pct=-100.0,
                    exit_reason="reconcile_sin_saldo",
                    opened_at=position.opened_at,
                    closed_at=iso_now(),
                    dry_run=False,
                    buy_signature=position.buy_signature,
                    sell_signature="",
                )
                self.history.record_closed_trade(closed)
                self.state.add_trade(closed)
                self.state.append_pnl_point(closed.closed_at, closed.pnl_sol)
                self.positions.pop(position.position_id, None)
                continue
            # Ignore tiny rounding differences from UI amount precision.
            if abs(balance - position.token_amount) / max(position.token_amount, 1e-12) > 0.02:
                logger.info(
                    messages.RECONCILE_UPDATE.format(
                        symbol=position.symbol or "?",
                        mint=position.mint,
                        token_amount=balance,
                    )
                )
                position.token_amount = float(balance)
                if position.token_amount > 0 and position.entry_sol:
                    position.entry_price_sol = position.entry_sol / position.token_amount
                self.history.upsert_position(position)
                self._record_position_feed(
                    position,
                    action="reconcile",
                    reason=f"saldo ajustado a {balance:.6f} tokens",
                )

    def _register_bot(self, status: str) -> None:
        self.state.register_bot(
            {
                "id": self.config.bot.id,
                "name": self.config.bot.name,
                "strategy": self.config.bot.strategy,
                "status": status,
                "dry_run": self.config.dry_run,
                "started_at": self.started_at,
                "source": self.config.source.kind,
                "buy_amount_sol": self.config.trading.buy_amount_sol,
                "max_open_positions": self.config.trading.max_open_positions,
                "max_total_exposure_sol": self.config.trading.max_total_exposure_sol,
                "take_profit_pct": self.config.trading.take_profit_pct,
                "stop_loss_pct": self.config.trading.stop_loss_pct,
                "max_hold_seconds": self.config.trading.max_hold_seconds,
                "open_positions": 0,
                "exposure_sol": 0.0,
                "realized_pnl_sol": 0.0,
                "unrealized_pnl_sol": 0.0,
                "total_pnl_sol": 0.0,
                "fees_paid_sol": 0.0,
            }
        )

    def _refresh_dashboard(self) -> None:
        open_positions = [
            position
            for position in self.positions.values()
            if bool(position.dry_run) == bool(self.config.dry_run)
        ]
        stuck_count = sum(1 for position in open_positions if position.status == "stuck")
        realized = self.history.realized_pnl_sol(
            self.config.bot.id,
            dry_run=self.config.dry_run,
            include_invalid=False,
        )
        unrealized = sum(position.unrealized_pnl_sol for position in open_positions)
        closed_count = self.history.closed_trade_count(
            self.config.bot.id,
            dry_run=self.config.dry_run,
            include_invalid=False,
        )
        fees_paid = self.history.fees_paid_sol(
            self.config.bot.id,
            dry_run=self.config.dry_run,
            include_invalid=False,
        )
        self.state.set_bot_positions(self.config.bot.id, open_positions)
        self.state.update_bot(
            self.config.bot.id,
            status="detenido" if self._stop.is_set() else "en_ejecucion",
            dry_run=self.config.dry_run,
            open_positions=len(open_positions),
            stuck_positions=stuck_count,
            exposure_sol=current_exposure_sol(open_positions),
            realized_pnl_sol=realized,
            unrealized_pnl_sol=unrealized,
            total_pnl_sol=realized + unrealized,
            fees_paid_sol=fees_paid,
            closed_trades_total=closed_count,
            updated_at=iso_now(),
        )

    async def _stop_after(self, duration_seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=duration_seconds)
        except asyncio.TimeoutError:
            logger.info("Tiempo máximo de ejecución alcanzado. Cerrando el bot.")
            self.request_stop()

    async def _refresh_sol_price(self) -> None:
        feed = self.sol_price_feed
        if feed is None:
            return
        try:
            quote = await feed.refresh()
        except Exception as exc:
            logger.warning("No se pudo actualizar el precio SOL/USDT: %s", exc)
            return
        self.state.set_sol_price(quote)

    async def _sol_price_loop(self) -> None:
        interval = max(self.config.dashboard.sol_price_refresh_seconds, 5.0)
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
                break
            except asyncio.TimeoutError:
                await self._refresh_sol_price()

    async def _run_screening_sidecar(self) -> None:
        """Co-run paper trending screener when screening.enabled (never signs)."""
        if not self.config.screening.enabled:
            return
        if not self.config.screening.paper_only:
            logger.error(
                "screening.paper_only=false rechazado; el sidecar solo corre en paper."
            )
            return
        from pumpfun_bot.screening.engine import PaperScreeningEngine

        sol_provider = None
        if self.sol_price_feed is not None:
            feed = self.sol_price_feed

            def sol_provider() -> float | None:
                quote = feed.cached_quote()
                if not quote.available or quote.usdt is None:
                    return None
                try:
                    value = float(quote.usdt)
                except (TypeError, ValueError):
                    return None
                return value if value > 0 else None

        engine = PaperScreeningEngine(
            self.config.screening,
            state=self.state,
            sol_usd_provider=sol_provider,
        )
        self._screening_engine = engine
        logger.info(
            "Sidecar PAPER screening activo bot_id=%s db=%s",
            self.config.screening.bot_id,
            self.config.screening.sqlite_path,
        )
        try:
            await engine.run()
        except asyncio.CancelledError:
            engine.request_stop()
            raise

    async def _shutdown(self) -> None:
        logger.info(messages.SHUTDOWN.format(open_positions=len(self.positions)))
        if self.config.trading.close_positions_on_shutdown:
            for position in list(self.positions.values()):
                quote = None
                if self.pricer is not None:
                    try:
                        quote = await self.pricer.quote_mint(position.mint)
                    except Exception:
                        quote = None
                await self._close_position(position, "apagado", quote)
        elif self.positions:
            logger.info(messages.SHUTDOWN_KEEP)
        self._refresh_dashboard()
        self.state.update_bot(self.config.bot.id, status="detenido")
        if self.dashboard is not None:
            # Keep the process alive only while run() is active; stop with the bot.
            await self.dashboard.stop()
        if self._rpc is not None:
            await self._rpc.close()
        if self._owns_sol_price_feed and self.sol_price_feed is not None:
            # Safe when the feed shares the engine session (close is a no-op then).
            await self.sol_price_feed.close()
            self.sol_price_feed = None
        if self._session is not None:
            await self._session.close()
            self._session = None
        if self._owns_history:
            self.history.close()
        logger.info(messages.ENGINE_STOPPED)
