"""Load YAML config, apply environment overrides, and keep DRY_RUN on by default."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from pumpfun_bot.screening.settings import (
    DEFAULT_PROTECTED_NAME_FRAGMENTS,
    DEFAULT_PROTECTED_TICKERS,
    PaperExitConfig,
    ScoringConfig,
    ScreeningFeeConfig,
    ScreeningFilterConfig,
)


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
class ScreeningConfig:
    """Paper screener (on by default). Never places live trades from this module."""

    enabled: bool = True
    paper_only: bool = True
    bot_id: str = "trending-1"
    bot_name: str = "Trending Screener"
    window: str = "1h"
    scan_interval_seconds: float = 60.0
    price_poll_seconds: float = 5.0
    summary_interval_seconds: float = 300.0
    position_size_sol: float = 0.05
    max_open_positions: int = 5
    max_total_exposure_sol: float = 0.25
    daily_loss_cap_sol: float = 0.10
    kill_switch_env: str = "SCREENING_KILL_SWITCH"
    kill_switch_file: str = "data/screening.kill"
    sqlite_path: str = "data/screening.paper.sqlite"
    jupiter_trending_url: str = "https://lite-api.jup.ag/tokens/v2/toptrending/{window}"
    dexscreener_tokens_url: str = "https://api.dexscreener.com/tokens/v1/solana/{mints}"
    dex_batch_size: int = 30
    request_timeout_seconds: float = 20.0
    http_max_retries: int = 5
    http_base_backoff_seconds: float = 1.0
    filters: ScreeningFilterConfig = field(default_factory=ScreeningFilterConfig)
    scoring: ScoringConfig = field(default_factory=ScoringConfig)
    exits: PaperExitConfig = field(default_factory=PaperExitConfig)
    paper_fees: ScreeningFeeConfig = field(default_factory=ScreeningFeeConfig)

    def public_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "paper_only": self.paper_only,
            "bot_id": self.bot_id,
            "bot_name": self.bot_name,
            "window": self.window,
            "scan_interval_seconds": self.scan_interval_seconds,
            "price_poll_seconds": self.price_poll_seconds,
            "summary_interval_seconds": self.summary_interval_seconds,
            "position_size_sol": self.position_size_sol,
            "max_open_positions": self.max_open_positions,
            "max_total_exposure_sol": self.max_total_exposure_sol,
            "daily_loss_cap_sol": self.daily_loss_cap_sol,
            "sqlite_path": self.sqlite_path,
            "filters": {
                "min_liquidity_usd": self.filters.min_liquidity_usd,
                "min_volume_24h_usd": self.filters.min_volume_24h_usd,
                "min_volume_liquidity_ratio_24h": self.filters.min_volume_liquidity_ratio_24h,
                "max_volume_liquidity_ratio_24h": self.filters.max_volume_liquidity_ratio_24h,
                "max_top10_holders_pct": self.filters.max_top10_holders_pct,
                "min_holders": self.filters.min_holders,
                "min_organic_score": self.filters.min_organic_score,
                "reject_paid_boosts": self.filters.reject_paid_boosts,
                "min_pair_age_minutes": self.filters.min_pair_age_minutes,
                "min_market_cap_usd": self.filters.min_market_cap_usd,
                "max_market_cap_usd": self.filters.max_market_cap_usd,
            },
            "scoring": {
                "min_score_to_enter": self.scoring.min_score_to_enter,
                "penalty_boosts": self.scoring.penalty_boosts,
            },
            "exits": {
                "take_profit_pct": self.exits.take_profit_pct,
                "take_profit_sell_fraction": self.exits.take_profit_sell_fraction,
                "stop_loss_pct": self.exits.stop_loss_pct,
                "trailing_stop_pct": self.exits.trailing_stop_pct,
                "max_hold_hours": self.exits.max_hold_hours,
                "hold_limit_seconds": self.exits.hold_limit_seconds,
            },
            "paper_fees": {
                "amm_fee_bps": self.paper_fees.amm_fee_bps,
                "platform_fee_bps": self.paper_fees.platform_fee_bps,
                "extra_slippage_pct": self.paper_fees.extra_slippage_pct,
            },
        }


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
    screening: ScreeningConfig = field(default_factory=ScreeningConfig)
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
            "screening": self.screening.public_dict(),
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
    screening_raw = raw.get("screening") or {}

    # DRY_RUN stays on unless the YAML explicitly sets dry_run: false.
    dry_run = _as_bool(raw.get("dry_run"), True)
    env_dry_run = os.environ.get("DRY_RUN")
    if env_dry_run is not None and env_dry_run.strip() != "":
        dry_run = _as_bool(env_dry_run, True)

    screening = _load_screening_config(screening_raw)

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
        screening=screening,
        config_path=str(config_path),
    )
    return cfg


def _load_screening_config(screening_raw: dict[str, Any]) -> ScreeningConfig:
    filters_raw = screening_raw.get("filters") or {}
    scoring_raw = screening_raw.get("scoring") or {}
    exits_raw = screening_raw.get("exits") or {}
    fees_raw = screening_raw.get("paper_fees") or screening_raw.get("fees") or {}

    enabled = _as_bool(screening_raw.get("enabled"), True)
    env_enabled = os.environ.get("SCREENING_ENABLED")
    if env_enabled is not None and env_enabled.strip() != "":
        enabled = _as_bool(env_enabled, True)

    paper_only = _as_bool(screening_raw.get("paper_only"), True)
    env_paper = os.environ.get("SCREENING_PAPER_ONLY")
    if env_paper is not None and env_paper.strip() != "":
        paper_only = _as_bool(env_paper, True)
    if not paper_only:
        paper_only = True

    protected_tickers = _as_str_list(filters_raw.get("protected_tickers"))
    if not protected_tickers:
        protected_tickers = list(DEFAULT_PROTECTED_TICKERS)
    protected_names = _as_str_list(filters_raw.get("protected_name_fragments"))
    if not protected_names:
        protected_names = list(DEFAULT_PROTECTED_NAME_FRAGMENTS)

    window = str(
        os.environ.get("SCREENING_WINDOW")
        or screening_raw.get("window")
        or "1h"
    ).strip() or "1h"

    require_sol = filters_raw.get("require_sol_price")
    if require_sol is None:
        require_sol = filters_raw.get("require_price_native", True)

    return ScreeningConfig(
        enabled=enabled,
        paper_only=paper_only,
        bot_id=str(screening_raw.get("bot_id") or "trending-1"),
        bot_name=str(screening_raw.get("bot_name") or "Trending Screener"),
        window=window,
        scan_interval_seconds=_as_float(screening_raw.get("scan_interval_seconds"), 60.0),
        price_poll_seconds=_as_float(screening_raw.get("price_poll_seconds"), 5.0),
        summary_interval_seconds=_as_float(
            screening_raw.get("summary_interval_seconds"), 300.0
        ),
        position_size_sol=_as_float(
            os.environ.get("SCREENING_POSITION_SIZE_SOL")
            or screening_raw.get("position_size_sol"),
            0.05,
        ),
        max_open_positions=_as_int(screening_raw.get("max_open_positions"), 5),
        max_total_exposure_sol=_as_float(
            screening_raw.get("max_total_exposure_sol"), 0.25
        ),
        daily_loss_cap_sol=_as_float(screening_raw.get("daily_loss_cap_sol"), 0.10),
        kill_switch_env=str(
            screening_raw.get("kill_switch_env") or "SCREENING_KILL_SWITCH"
        ),
        kill_switch_file=str(
            screening_raw.get("kill_switch_file") or "data/screening.kill"
        ),
        sqlite_path=str(
            screening_raw.get("sqlite_path") or "data/screening.paper.sqlite"
        ),
        jupiter_trending_url=str(
            screening_raw.get("jupiter_trending_url")
            or "https://lite-api.jup.ag/tokens/v2/toptrending/{window}"
        ),
        dexscreener_tokens_url=str(
            screening_raw.get("dexscreener_tokens_url")
            or "https://api.dexscreener.com/tokens/v1/solana/{mints}"
        ),
        dex_batch_size=_as_int(screening_raw.get("dex_batch_size"), 30),
        request_timeout_seconds=_as_float(
            screening_raw.get("request_timeout_seconds"), 20.0
        ),
        http_max_retries=_as_int(screening_raw.get("http_max_retries"), 5),
        http_base_backoff_seconds=_as_float(
            screening_raw.get("http_base_backoff_seconds"), 1.0
        ),
        filters=ScreeningFilterConfig(
            min_liquidity_usd=_as_float(filters_raw.get("min_liquidity_usd"), 100_000.0),
            min_volume_24h_usd=_as_float(filters_raw.get("min_volume_24h_usd"), 50_000.0),
            min_volume_liquidity_ratio_24h=_as_float(
                filters_raw.get("min_volume_liquidity_ratio_24h"), 0.5
            ),
            max_volume_liquidity_ratio_24h=_as_float(
                filters_raw.get("max_volume_liquidity_ratio_24h"), 20.0
            ),
            min_liquidity_mcap_pct=_as_float(
                filters_raw.get("min_liquidity_mcap_pct"), 5.0
            ),
            max_top10_holders_pct=_as_float(
                filters_raw.get("max_top10_holders_pct"), 35.0
            ),
            min_holders=_as_int(filters_raw.get("min_holders"), 200),
            min_organic_score=_as_float(filters_raw.get("min_organic_score"), 50.0),
            reject_paid_boosts=_as_bool(filters_raw.get("reject_paid_boosts"), True),
            max_dev_prior_launches=_as_int(
                filters_raw.get("max_dev_prior_launches"), 10
            ),
            min_pair_age_minutes=_as_float(
                filters_raw.get("min_pair_age_minutes"), 60.0
            ),
            min_market_cap_usd=_as_float(
                filters_raw.get("min_market_cap_usd"), 100_000.0
            ),
            max_market_cap_usd=_as_float(
                filters_raw.get("max_market_cap_usd"), 5_000_000.0
            ),
            min_price_change_1h_pct=_as_float(
                filters_raw.get("min_price_change_1h_pct"), 0.0
            ),
            min_price_change_24h_pct=_as_float(
                filters_raw.get("min_price_change_24h_pct"), 5.0
            ),
            max_price_change_1h_pct=_as_float(
                filters_raw.get("max_price_change_1h_pct"), 80.0
            ),
            max_price_change_24h_pct=_as_float(
                filters_raw.get("max_price_change_24h_pct"), 200.0
            ),
            require_sol_price=_as_bool(require_sol, True),
            reject_missing_dex_pair=_as_bool(
                filters_raw.get("reject_missing_dex_pair"), True
            ),
            protected_tickers=protected_tickers,
            protected_name_fragments=protected_names,
        ),
        scoring=ScoringConfig(
            weight_volume_1h=_as_float(scoring_raw.get("weight_volume_1h"), 25.0),
            weight_organic_buyers=_as_float(
                scoring_raw.get("weight_organic_buyers"), 20.0
            ),
            weight_organic_buy_volume=_as_float(
                scoring_raw.get("weight_organic_buy_volume"), 15.0
            ),
            weight_trend_1h=_as_float(scoring_raw.get("weight_trend_1h"), 20.0),
            weight_organic_score=_as_float(
                scoring_raw.get("weight_organic_score"), 15.0
            ),
            penalty_boosts=_as_float(scoring_raw.get("penalty_boosts"), 20.0),
            penalty_top_holders=_as_float(
                scoring_raw.get("penalty_top_holders"), 10.0
            ),
            volume_1h_cap_usd=_as_float(
                scoring_raw.get("volume_1h_cap_usd"), 250_000.0
            ),
            organic_buyers_cap=_as_float(scoring_raw.get("organic_buyers_cap"), 50.0),
            organic_buy_volume_cap_usd=_as_float(
                scoring_raw.get("organic_buy_volume_cap_usd"), 50_000.0
            ),
            trend_1h_cap_pct=_as_float(scoring_raw.get("trend_1h_cap_pct"), 40.0),
            organic_score_cap=_as_float(scoring_raw.get("organic_score_cap"), 100.0),
            boosts_soft_cap=_as_float(scoring_raw.get("boosts_soft_cap"), 5.0),
            top_holders_soft_start_pct=_as_float(
                scoring_raw.get("top_holders_soft_start_pct"), 15.0
            ),
            top_holders_soft_cap_pct=_as_float(
                scoring_raw.get("top_holders_soft_cap_pct"), 35.0
            ),
            min_score_to_enter=_as_float(scoring_raw.get("min_score_to_enter"), 45.0),
        ),
        exits=PaperExitConfig(
            take_profit_pct=_as_float(exits_raw.get("take_profit_pct"), 25.0),
            take_profit_sell_fraction=_as_float(
                exits_raw.get("take_profit_sell_fraction"), 0.5
            ),
            stop_loss_pct=_as_float(exits_raw.get("stop_loss_pct"), 12.0),
            trailing_stop_pct=_as_float(exits_raw.get("trailing_stop_pct"), 22.0),
            max_hold_hours=_as_float(exits_raw.get("max_hold_hours"), 24.0),
            max_hold_seconds=_as_float(exits_raw.get("max_hold_seconds"), 0.0),
            min_hold_seconds=_as_float(exits_raw.get("min_hold_seconds"), 30.0),
        ),
        paper_fees=ScreeningFeeConfig(
            amm_fee_bps=_as_int(fees_raw.get("amm_fee_bps"), 25),
            platform_fee_bps=_as_int(fees_raw.get("platform_fee_bps"), 50),
            priority_fee_sol=_as_float(fees_raw.get("priority_fee_sol"), 0.00005),
            network_fee_sol=_as_float(fees_raw.get("network_fee_sol"), 0.000005),
            extra_slippage_pct=_as_float(fees_raw.get("extra_slippage_pct"), 1.0),
        ),
    )
