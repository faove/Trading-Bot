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
    return parser


async def _run(args: argparse.Namespace) -> None:
    config = load_config(args.config)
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
