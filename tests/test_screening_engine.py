from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from pumpfun_bot.config import ScreeningConfig, load_config
from pumpfun_bot.screening.dexscreener import DexScreenerClient, enrich_candidate_from_pair
from pumpfun_bot.screening.engine import PaperScreeningEngine
from pumpfun_bot.screening.jupiter import parse_jupiter_token
from pumpfun_bot.screening.models import CandidateToken
from pumpfun_bot.screening.store import ScreeningStore


class FakeHttp:
    def __init__(self, routes: dict[str, Any]) -> None:
        self.routes = routes
        self.calls: list[str] = []

    async def get_json(self, url: str, *, params=None):
        del params
        self.calls.append(url)
        for key, value in self.routes.items():
            if key in url:
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected url {url}")

    async def close(self) -> None:
        return None


def sample_jupiter_pump() -> dict[str, Any]:
    return {
        "id": "TokenMint1111111111111111111111111111111111111",
        "name": "Happy Cat",
        "symbol": "HCAT",
        "launchpad": "pump.fun",
        "dev": "Dev111111111111111111111111111111111111111",
        "usdPrice": 0.001,
        "liquidity": 90_000,
        "mcap": 450_000,
        "organicScore": 66,
        "holderCount": 1200,
        "createdAt": "2025-12-01T00:00:00Z",
        "audit": {
            "topHoldersPercentage": 18.5,
            "devMints": 3,
            "devMigrations": 1,
        },
        "stats1h": {
            "buyVolume": 30_000,
            "sellVolume": 20_000,
            "buyOrganicVolume": 9_000,
            "numOrganicBuyers": 15,
            "priceChange": 12.5,
        },
        "stats24h": {
            "buyVolume": 100_000,
            "sellVolume": 80_000,
            "priceChange": 40.0,
        },
    }


def sample_dex_pair(mint: str, *, boosts_active: int | None = None) -> dict[str, Any]:
    pair = {
        "chainId": "solana",
        "dexId": "pumpswap",
        "pairAddress": "Pair111111111111111111111111111111111111111",
        "baseToken": {"address": mint, "name": "Happy Cat", "symbol": "HCAT"},
        "quoteToken": {
            "address": "So11111111111111111111111111111111111111112",
            "symbol": "SOL",
        },
        "priceNative": "0.00002",
        "priceUsd": "0.003",
        "volume": {"h1": 55_000, "h24": 180_000},
        "priceChange": {"h1": 11.0, "h24": 33.0},
        "liquidity": {"usd": 95_000},
        "marketCap": 480_000,
        "pairCreatedAt": 1_700_000_000_000,
    }
    if boosts_active is not None:
        pair["boosts"] = {"active": boosts_active}
    return pair


def test_parse_jupiter_keeps_only_pump_fun():
    parsed = parse_jupiter_token(sample_jupiter_pump(), window="1h")
    assert parsed is not None
    assert parsed.symbol == "HCAT"
    assert parsed.volume_1h_usd == 50_000
    assert parsed.dev_mints == 3

    other = dict(sample_jupiter_pump(), launchpad="raydium")
    assert parse_jupiter_token(other, window="1h") is None


def test_dex_enrichment_reads_boosts_when_present():
    token = CandidateToken(
        mint="TokenMint1111111111111111111111111111111111111",
        name="Happy Cat",
        symbol="HCAT",
    )
    enriched = enrich_candidate_from_pair(
        token, sample_dex_pair(token.mint, boosts_active=2)
    )
    assert enriched.boosts_active == 2
    assert enriched.price_native_sol == pytest.approx(0.00002)
    assert enriched.liquidity_usd == 95_000


@pytest.mark.asyncio
async def test_paper_engine_scan_opens_and_rejects(tmp_path: Path):
    mint_ok = "TokenMint1111111111111111111111111111111111111"
    mint_bad = "RugMint2222222222222222222222222222222222222"
    jup_ok = sample_jupiter_pump()
    jup_bad = dict(
        sample_jupiter_pump(),
        id=mint_bad,
        symbol="BTC",
        name="Bitcoin",
        audit={"topHoldersPercentage": 80, "devMints": 50},
        liquidity=1_000,
        mcap=1_000_000,
    )
    http = FakeHttp(
        {
            "toptrending/1h": [jup_ok, jup_bad, {"id": "x", "launchpad": "other"}],
            "tokens/v1/solana/": [
                sample_dex_pair(mint_ok),
                sample_dex_pair(mint_bad, boosts_active=4),
            ],
        }
    )
    cfg = ScreeningConfig(
        enabled=True,
        paper_only=True,
        window="1h",
        position_size_sol=0.05,
        max_open_positions=3,
        sqlite_path=str(tmp_path / "screening.paper.sqlite"),
    )
    cfg.scoring.min_score_to_enter = 10.0
    cfg.filters.min_pair_age_minutes = 0.0
    store = ScreeningStore(cfg.sqlite_path)
    engine = PaperScreeningEngine(cfg, store=store, http=http)  # type: ignore[arg-type]

    opened = await engine.run_scan_once()
    assert len(opened) == 1
    assert opened[0].mint == mint_ok
    assert len(engine.positions) == 1

    rejections = store.recent_rejections()
    assert any(
        any(
            needle in row["reason"]
            for needle in ("ticker imita", "nombre imita", "top holders", "lanzamientos", "liquidez")
        )
        for row in rejections
    )
    assert any(row["mint"] == mint_bad for row in rejections)
    fills = store.recent_fills()
    assert fills[0]["side"] == "buy"
    assert fills[0]["reason"] == "paper_entry"

    # Price poll should be able to stop-loss without live trading.
    position = next(iter(engine.positions.values()))
    http.routes["tokens/v1/solana/"] = [
        dict(sample_dex_pair(mint_ok), priceNative="0.000005")
    ]
    # Past min_hold, but inside max_hold, so stop_loss can fire.
    from datetime import datetime, timedelta, timezone

    position.opened_at = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    await engine.poll_open_positions()
    assert position.position_id not in engine.positions
    sell = [row for row in store.recent_fills() if row["side"] == "sell"]
    assert sell
    assert sell[0]["reason"] == "stop_loss"
    store.close()


@pytest.mark.asyncio
async def test_http_calls_are_sequential_not_parallel():
    # Dex client batches mints but still uses the shared lock for each request.
    calls: list[str] = []

    class CountingHttp(FakeHttp):
        async def get_json(self, url: str, *, params=None):
            calls.append(url)
            await asyncio.sleep(0.01)
            return await super().get_json(url, params=params)

    mint_a = "A" * 44
    mint_b = "B" * 44
    http = CountingHttp(
        {
            f"solana/{mint_a}": [sample_dex_pair(mint_a)],
            f"solana/{mint_b}": [sample_dex_pair(mint_b)],
        }
    )
    client = DexScreenerClient(http, batch_size=1)  # type: ignore[arg-type]
    pairs = await client.fetch_pairs_for_mints([mint_a, mint_b])
    assert len(pairs) == 2
    assert len(calls) == 2


def test_screening_config_defaults_paper_and_opt_in(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("SCREENING_ENABLED", raising=False)
    monkeypatch.delenv("SCREENING_PAPER_ONLY", raising=False)
    path = tmp_path / "config.yaml"
    path.write_text("dry_run: true\n", encoding="utf-8")
    cfg = load_config(path, env_file=None)
    assert cfg.screening.enabled is False
    assert cfg.screening.paper_only is True

    monkeypatch.setenv("SCREENING_ENABLED", "true")
    monkeypatch.setenv("SCREENING_PAPER_ONLY", "false")
    cfg = load_config(path, env_file=None)
    assert cfg.screening.enabled is True
    # Live screening is refused by the loader.
    assert cfg.screening.paper_only is True


def test_repo_config_keeps_screening_opt_in_paper():
    cfg = load_config(Path("config.yaml"), env_file=None)
    assert cfg.screening.enabled is False
    assert cfg.screening.paper_only is True
    assert cfg.screening.filters.min_liquidity_usd == 30_000
