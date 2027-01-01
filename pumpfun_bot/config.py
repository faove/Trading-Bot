"""Load YAML config, apply environment overrides, and keep DRY_RUN on by default."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "si", "sí"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _as_float(value: Any, default: float) -> float:
    if value is None or value == "":
        return default
    return float(value)


def _as_int(value: Any, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _as_str_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return [str(item).strip() for item in value if str(item).strip()]


@dataclass
class BotIdentity:
    id: str = "pumpfun-launch-1"
    name: str = "Cazador de lanzamientos"
    strategy: str = "launch_sniper"


@dataclass
class SourceConfig:
    kind: str = "pumpportal"
    pumpportal_ws_url: str = "wss://pumpportal.fun/api/data"
    rpc_url: str = "https://solana-rpc.publicnode.com"
    rpc_ws_url: str = "wss://solana-rpc.publicnode.com"
    replay_path: str = "data/sample_new_tokens.jsonl"
    replay_delay_seconds: float = 0.15
    reconnect_seconds: float = 3.0


@dataclass
class FilterConfig:
    min_market_cap_sol: float = 27.9
    max_market_cap_sol: float = 80.0
    min_virtual_sol_reserves: float = 30.0
    min_initial_buy_sol: float = 0.0
    max_initial_buy_sol: float = 8.0
    skip_mayhem_mode: bool = False
    creator_blocklist: list[str] = field(default_factory=list)
    name_keywords_include: list[str] = field(default_factory=list)
    name_keywords_exclude: list[str] = field(default_factory=list)
    symbol_keywords_include: list[str] = field(default_factory=list)
    symbol_keywords_exclude: list[str] = field(default_factory=list)


@dataclass
class TradingConfig:
    buy_amount_sol: float = 0.01
    max_open_positions: int = 3
    max_total_exposure_sol: float = 0.03
    take_profit_pct: float = 25.0
    stop_loss_pct: float = 15.0
    max_hold_seconds: float = 90.0
    # Ignore TP/SL until this many seconds after entry (noise / fill lag).
    min_hold_seconds: float = 2.0
    # Require N consecutive below-SL quotes before firing stop_loss.
    stop_loss_confirmations: int = 2
    slippage_pct: float = 15.0
    priority_fee_sol: float = 0.00005
    poll_interval_seconds: float = 2.0
    pool: str = "pump"
    # Prefer preflight simulation in live mode so bad txs fail before fees.
    # Set true only if you accept landing more often at the cost of silent fails.
    skip_preflight: bool = False
    confirm_commitment: str = "confirmed"
    confirm_timeout_seconds: float = 60.0
    confirm_poll_seconds: float = 1.5
    sell_retry_base_seconds: float = 5.0
    sell_retry_max_seconds: float = 120.0
    reconcile_wallet_on_start: bool = True
    close_positions_on_shutdown: bool = False


@dataclass
class FeeConfig:
    # pump.fun Global.fee_basis_points on mainnet (~95 bps as of 2026).
    pump_protocol_fee_bps: int = 95
    # PumpPortal Local Transaction API fee (documented 0.5%).
    pumpportal_local_fee_bps: int = 50
    # Typical signature base fee (~5000 lamports).
    base_network_fee_sol: float = 0.000005
    # Small dry-run haircut on top of constant-product impact (NOT trading.slippage_pct).
    extra_slippage_pct: float = 1.0


@dataclass
class PricingConfig:
    min_virtual_sol_reserves: float = 15.0
    max_virtual_sol_reserves: float = 150.0
    max_price_jump_ratio: float = 5.0
    require_sol_quote: bool = True
    reject_mayhem: bool = True


@dataclass
class DashboardConfig:
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8787
    sol_price_refresh_seconds: float = 45.0
    # Optional app-level basic auth (protects against other containers on the docker net).
    # Prefer DASHBOARD_USER + DASHBOARD_PASSWORD_HASH, or TRADING_DASHBOARD_AUTH=user:hash.
    basic_auth_user: str = ""
    basic_auth_password_hash: str = ""


@dataclass
class HistoryConfig:
    sqlite_path: str = "data/trades.sqlite"


@dataclass
class LoggingConfig:
    level: str = "INFO"
    file: str = "logs/bot.log"


@dataclass
class AppConfig:
    dry_run: bool = True
    bot: BotIdentity = field(default_factory=BotIdentity)
    source: SourceConfig = field(default_factory=SourceConfig)
    filters: FilterConfig = field(default_factory=FilterConfig)
    trading: TradingConfig = field(default_factory=TradingConfig)
    fees: FeeConfig = field(default_factory=FeeConfig)
    pricing: PricingConfig = field(default_factory=PricingConfig)
    dashboard: DashboardConfig = field(default_factory=DashboardConfig)
    history: HistoryConfig = field(default_factory=HistoryConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    config_path: str = "config.yaml"

    def public_dict(self) -> dict[str, Any]:
        """Safe snapshot for logs and the dashboard. Never includes secrets."""
        return {
            "dry_run": self.dry_run,
            "bot": {
                "id": self.bot.id,
                "name": self.bot.name,
                "strategy": self.bot.strategy,
            },
            "source": {"kind": self.source.kind},
            "trading": {
                "buy_amount_sol": self.trading.buy_amount_sol,
                "max_open_positions": self.trading.max_open_positions,
                "max_total_exposure_sol": self.trading.max_total_exposure_sol,
                "take_profit_pct": self.trading.take_profit_pct,
                "stop_loss_pct": self.trading.stop_loss_pct,
                "max_hold_seconds": self.trading.max_hold_seconds,
                "min_hold_seconds": self.trading.min_hold_seconds,
                "stop_loss_confirmations": self.trading.stop_loss_confirmations,
                "slippage_pct": self.trading.slippage_pct,
                "priority_fee_sol": self.trading.priority_fee_sol,
                "skip_preflight": self.trading.skip_preflight,
                "confirm_commitment": self.trading.confirm_commitment,
                "confirm_timeout_seconds": self.trading.confirm_timeout_seconds,
                "reconcile_wallet_on_start": self.trading.reconcile_wallet_on_start,
            },
            "fees": {
                "pump_protocol_fee_bps": self.fees.pump_protocol_fee_bps,
                "pumpportal_local_fee_bps": self.fees.pumpportal_local_fee_bps,
                "base_network_fee_sol": self.fees.base_network_fee_sol,
                "extra_slippage_pct": self.fees.extra_slippage_pct,
            },
            "pricing": {
                "min_virtual_sol_reserves": self.pricing.min_virtual_sol_reserves,
                "max_virtual_sol_reserves": self.pricing.max_virtual_sol_reserves,
                "max_price_jump_ratio": self.pricing.max_price_jump_ratio,
                "require_sol_quote": self.pricing.require_sol_quote,
                "reject_mayhem": self.pricing.reject_mayhem,
            },
            "dashboard": {
                "enabled": self.dashboard.enabled,
                "host": self.dashboard.host,
                "port": self.dashboard.port,
                "sol_price_refresh_seconds": self.dashboard.sol_price_refresh_seconds,
                "basic_auth_enabled": bool(self.dashboard.basic_auth_user),
            },
        }


def _dashboard_auth_from_env() -> dict[str, str]:
    """Resolve optional app-level basic auth from env."""
    user = (os.environ.get("DASHBOARD_USER") or "").strip()
    password_hash = (os.environ.get("DASHBOARD_PASSWORD_HASH") or "").strip()
    combined = (os.environ.get("TRADING_DASHBOARD_AUTH") or "").strip()
    if (not user or not password_hash) and combined and ":" in combined:
        # Traefik-style user:hash (hash may contain ':'; keep first split only).
        left, right = combined.split(":", 1)
        user = user or left.strip()
        password_hash = password_hash or right.strip()
    # Compose often escapes bcrypt $ as $$ — normalize for Python bcrypt.
    password_hash = password_hash.replace("$$", "$")
    return {
        "basic_auth_user": user,
        "basic_auth_password_hash": password_hash,
    }


def load_config(path: str | Path = "config.yaml", env_file: str | Path | None = ".env") -> AppConfig:
    if env_file:
        load_dotenv(env_file, override=False)

    config_path = Path(path)
    raw: dict[str, Any] = {}
    if config_path.exists():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError("config.yaml must contain a mapping")
        raw = loaded

    bot_raw = raw.get("bot") or {}
    source_raw = raw.get("source") or {}
    filters_raw = raw.get("filters") or {}
    trading_raw = raw.get("trading") or {}
    fees_raw = raw.get("fees") or {}
    pricing_raw = raw.get("pricing") or {}
    dashboard_raw = raw.get("dashboard") or {}
    history_raw = raw.get("history") or {}
    logging_raw = raw.get("logging") or {}

    # DRY_RUN stays on unless the YAML explicitly sets dry_run: false.
    dry_run = _as_bool(raw.get("dry_run"), True)
    env_dry_run = os.environ.get("DRY_RUN")
    if env_dry_run is not None and env_dry_run.strip() != "":
        dry_run = _as_bool(env_dry_run, True)

    cfg = AppConfig(
        dry_run=dry_run,
        bot=BotIdentity(
            id=str(bot_raw.get("id") or "pumpfun-launch-1"),
            name=str(bot_raw.get("name") or "Cazador de lanzamientos"),
            strategy=str(bot_raw.get("strategy") or "launch_sniper"),
        ),
        source=SourceConfig(
            kind=str(source_raw.get("kind") or "pumpportal"),
            pumpportal_ws_url=str(
                os.environ.get("PUMPPORTAL_WS_URL")
                or source_raw.get("pumpportal_ws_url")
                or "wss://pumpportal.fun/api/data"
            ),
            rpc_url=str(
                os.environ.get("SOLANA_RPC_URL")
                or source_raw.get("rpc_url")
                or "https://solana-rpc.publicnode.com"
            ),
            rpc_ws_url=str(
                os.environ.get("SOLANA_RPC_WS_URL")
                or source_raw.get("rpc_ws_url")
                or "wss://solana-rpc.publicnode.com"
            ),
            replay_path=str(source_raw.get("replay_path") or "data/sample_new_tokens.jsonl"),
            replay_delay_seconds=_as_float(source_raw.get("replay_delay_seconds"), 0.15),
            reconnect_seconds=_as_float(source_raw.get("reconnect_seconds"), 3.0),
        ),
        filters=FilterConfig(
            min_market_cap_sol=_as_float(filters_raw.get("min_market_cap_sol"), 27.9),
            max_market_cap_sol=_as_float(filters_raw.get("max_market_cap_sol"), 80.0),
            min_virtual_sol_reserves=_as_float(filters_raw.get("min_virtual_sol_reserves"), 30.0),
            min_initial_buy_sol=_as_float(filters_raw.get("min_initial_buy_sol"), 0.0),
            max_initial_buy_sol=_as_float(filters_raw.get("max_initial_buy_sol"), 8.0),
            skip_mayhem_mode=_as_bool(filters_raw.get("skip_mayhem_mode"), False),
            creator_blocklist=_as_str_list(filters_raw.get("creator_blocklist")),
            name_keywords_include=_as_str_list(filters_raw.get("name_keywords_include")),
            name_keywords_exclude=_as_str_list(filters_raw.get("name_keywords_exclude")),
            symbol_keywords_include=_as_str_list(filters_raw.get("symbol_keywords_include")),
            symbol_keywords_exclude=_as_str_list(filters_raw.get("symbol_keywords_exclude")),
        ),
        trading=TradingConfig(
            buy_amount_sol=_as_float(trading_raw.get("buy_amount_sol"), 0.01),
            max_open_positions=_as_int(trading_raw.get("max_open_positions"), 3),
            max_total_exposure_sol=_as_float(trading_raw.get("max_total_exposure_sol"), 0.03),
            take_profit_pct=_as_float(trading_raw.get("take_profit_pct"), 25.0),
            stop_loss_pct=_as_float(trading_raw.get("stop_loss_pct"), 15.0),
            max_hold_seconds=_as_float(trading_raw.get("max_hold_seconds"), 90.0),
            min_hold_seconds=_as_float(trading_raw.get("min_hold_seconds"), 2.0),
            stop_loss_confirmations=_as_int(
                trading_raw.get("stop_loss_confirmations"), 2
            ),
            slippage_pct=_as_float(trading_raw.get("slippage_pct"), 15.0),
            priority_fee_sol=_as_float(trading_raw.get("priority_fee_sol"), 0.00005),
            poll_interval_seconds=_as_float(trading_raw.get("poll_interval_seconds"), 2.0),
            pool=str(trading_raw.get("pool") or "pump"),
            skip_preflight=_as_bool(trading_raw.get("skip_preflight"), False),
            confirm_commitment=str(
                trading_raw.get("confirm_commitment") or "confirmed"
            ).strip()
            or "confirmed",
            confirm_timeout_seconds=_as_float(
                trading_raw.get("confirm_timeout_seconds"), 60.0
            ),
            confirm_poll_seconds=_as_float(trading_raw.get("confirm_poll_seconds"), 1.5),
            sell_retry_base_seconds=_as_float(
                trading_raw.get("sell_retry_base_seconds"), 5.0
            ),
            sell_retry_max_seconds=_as_float(
                trading_raw.get("sell_retry_max_seconds"), 120.0
            ),
            reconcile_wallet_on_start=_as_bool(
                trading_raw.get("reconcile_wallet_on_start"), True
            ),
            close_positions_on_shutdown=_as_bool(
                trading_raw.get("close_positions_on_shutdown"), False
            ),
        ),
        fees=FeeConfig(
            pump_protocol_fee_bps=_as_int(fees_raw.get("pump_protocol_fee_bps"), 95),
            pumpportal_local_fee_bps=_as_int(fees_raw.get("pumpportal_local_fee_bps"), 50),
            base_network_fee_sol=_as_float(fees_raw.get("base_network_fee_sol"), 0.000005),
            extra_slippage_pct=_as_float(fees_raw.get("extra_slippage_pct"), 1.0),
        ),
        pricing=PricingConfig(
            min_virtual_sol_reserves=_as_float(
                pricing_raw.get("min_virtual_sol_reserves"), 15.0
            ),
            max_virtual_sol_reserves=_as_float(
                pricing_raw.get("max_virtual_sol_reserves"), 150.0
            ),
            max_price_jump_ratio=_as_float(pricing_raw.get("max_price_jump_ratio"), 5.0),
            require_sol_quote=_as_bool(pricing_raw.get("require_sol_quote"), True),
            reject_mayhem=_as_bool(pricing_raw.get("reject_mayhem"), True),
        ),
        dashboard=DashboardConfig(
            enabled=_as_bool(dashboard_raw.get("enabled"), True),
            host=str(os.environ.get("DASHBOARD_HOST") or dashboard_raw.get("host") or "127.0.0.1"),
            port=_as_int(os.environ.get("DASHBOARD_PORT") or dashboard_raw.get("port"), 8787),
            sol_price_refresh_seconds=_as_float(
                dashboard_raw.get("sol_price_refresh_seconds"), 45.0
            ),
            **_dashboard_auth_from_env(),
        ),
        history=HistoryConfig(
            sqlite_path=str(history_raw.get("sqlite_path") or "data/trades.sqlite"),
        ),
        logging=LoggingConfig(
            level=str(logging_raw.get("level") or "INFO"),
            file=str(logging_raw.get("file") or "logs/bot.log"),
        ),
        config_path=str(config_path),
    )
    return cfg
