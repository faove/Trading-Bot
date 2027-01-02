"""Command-line entry point."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal

from pumpfun_bot.config import load_config
from pumpfun_bot.engine import TradingEngine
from pumpfun_bot.history import resolve_sqlite_path
from pumpfun_bot.logging_setup import setup_logging
from pumpfun_bot import messages

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bot de trading para pump.fun (DRY_RUN activado por defecto)."
    )
    parser.add_argument("--config", default="config.yaml", help="Ruta del archivo de configuración")
    parser.add_argument(
        "--replay",
        metavar="JSONL",
        help="Reproduce una muestra grabada en lugar de escuchar en vivo",
    )
    parser.add_argument(
        "--source",
        choices=["pumpportal", "solana_logs", "replay"],
        help="Fuente de tokens nuevos",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=0,
        help="Detener el bot tras N segundos (0 = hasta Ctrl+C)",
    )
    parser.add_argument(
        "--no-dashboard",
        action="store_true",
        help="No arrancar el panel web local",
    )
    parser.add_argument(
        "--dashboard-port",
        type=int,
        help="Puerto del panel local (por defecto 8787)",
    )
    parser.add_argument(
        "--recompute-history",
        action="store_true",
        help=(
            "Marca outliers históricos como inválidos (sin borrar) y sale. "
            "Usa --recompute-history-dry-run para solo informar."
        ),
    )
    parser.add_argument(
        "--recompute-history-dry-run",
        action="store_true",
        help="Con --recompute-history: no escribe, solo muestra el informe",
    )
    parser.add_argument(
        "--paper-screen",
        action="store_true",
        help=(
            "Ejecuta solo el módulo de screening en PAPER (Jupiter+DexScreener). "
            "Nunca firma ni envía transacciones reales."
        ),
    )
    parser.add_argument(
        "--screening-window",
        choices=["5m", "1h", "6h", "24h"],
        help="Ventana de trending Jupiter para --paper-screen (por defecto config)",
    )
    return parser


async def _run_paper_screen(args: argparse.Namespace) -> None:
    config = load_config(args.config)
    config.screening.enabled = True
    config.screening.paper_only = True
    if args.screening_window:
        config.screening.window = args.screening_window
    if args.no_dashboard:
        config.dashboard.enabled = False
    if args.dashboard_port:
        config.dashboard.port = args.dashboard_port
    if args.duration and args.duration > 0:
        # Slightly faster loops help short smoke runs.
        config.screening.scan_interval_seconds = min(
            config.screening.scan_interval_seconds, max(args.duration / 2.0, 5.0)
        )
        config.screening.summary_interval_seconds = min(
            config.screening.summary_interval_seconds, max(args.duration / 2.0, 5.0)
        )

    setup_logging(config.logging.level, config.logging.file)
    logger.info(messages.CONFIG_LOADED.format(path=config.config_path))
    logger.info(
        "Modo PAPER SCREENING activado. DB=%s window=%s",
        config.screening.sqlite_path,
        config.screening.window,
    )

    from pumpfun_bot.dashboard.server import DashboardServer
    from pumpfun_bot.dashboard_state import DashboardState
    from pumpfun_bot.screening.engine import PaperScreeningEngine
    from pumpfun_bot.sol_usdt import SolUsdtPriceFeed

    state = DashboardState()
    sol_feed = SolUsdtPriceFeed(
        refresh_seconds=config.dashboard.sol_price_refresh_seconds
    )
    dashboard = None
    if config.dashboard.enabled:
        dashboard = DashboardServer(
            state,
            config.dashboard.host,
            config.dashboard.port,
            basic_auth_user=config.dashboard.basic_auth_user,
            basic_auth_password_hash=config.dashboard.basic_auth_password_hash,
        )
        await dashboard.start()
        logger.info(messages.DASHBOARD_READY.format(url=dashboard.url))

    engine = PaperScreeningEngine(
        config.screening,
        state=state,
        sol_usd_provider=lambda: (
            float(sol_feed.cached_quote().usdt)
            if sol_feed.cached_quote().available and sol_feed.cached_quote().usdt
            else None
        ),
    )
    loop = asyncio.get_running_loop()

    def _handle_signal() -> None:
        logger.info("Señal de parada recibida (paper screening).")
        engine.request_stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_signal)
        except NotImplementedError:
            pass

    duration = args.duration if args.duration and args.duration > 0 else None
    try:
        await sol_feed.refresh()
        state.set_sol_price(sol_feed.cached_quote())
        await engine.run(duration_seconds=duration)
    finally:
        if dashboard is not None:
            await dashboard.stop()
        await sol_feed.close()


async def _run(args: argparse.Namespace) -> None:
    if args.paper_screen:
        await _run_paper_screen(args)
        return

    config = load_config(args.config)
    if args.recompute_history or args.recompute_history_dry_run:
        from pumpfun_bot.recompute_history import recompute_history

        path = resolve_sqlite_path(config.history.sqlite_path, config.dry_run)
        result = recompute_history(
            path,
            dry_run=config.dry_run,
            apply=not args.recompute_history_dry_run,
        )
        print(f"DB: {result['db_path']}")
        print(f"Escaneadas: {result['scanned']}")
        print(f"Nuevas marcadas: {result['newly_flagged']} (apply={result['applied']})")
        print(
            f"P&L sin inválidas: {result['realized_pnl_excluding_invalid']:.6f} SOL "
            f"(antes {result['realized_pnl_including_invalid']:.6f} SOL)"
        )
        return
    if args.replay:
        config.source.kind = "replay"
        config.source.replay_path = args.replay
    if args.source:
        config.source.kind = args.source
    if args.no_dashboard:
        config.dashboard.enabled = False
    if args.dashboard_port:
        config.dashboard.port = args.dashboard_port

    setup_logging(config.logging.level, config.logging.file)
    logger.info(messages.CONFIG_LOADED.format(path=config.config_path))
    history_path = resolve_sqlite_path(config.history.sqlite_path, config.dry_run)
    logger.info(messages.HISTORY_READY.format(path=history_path))

    engine = TradingEngine(config)
    loop = asyncio.get_running_loop()

    def _handle_signal() -> None:
        logger.info("Señal de parada recibida.")
        engine.request_stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_signal)
        except NotImplementedError:
            pass

    duration = args.duration if args.duration and args.duration > 0 else None
    await engine.run(duration_seconds=duration)


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
