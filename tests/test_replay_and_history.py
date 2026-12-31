import json
from pathlib import Path

from pumpfun_bot.history import TradeHistory
from pumpfun_bot.models import Decision
from pumpfun_bot.sources.normalize import token_from_pumpportal
from pumpfun_bot.sources.replay import ReplaySource
from tests.conftest import make_token


def test_normalize_pumpportal_create_event():
    payload = {
        "txType": "create",
        "mint": "LWrqvaG12EebEzq8Hq8NKHMroS674JTipWGsYKJpump",
        "name": "ClubPad",
        "symbol": "CLUB",
        "traderPublicKey": "4P9Mbu7VEnis26nhitETvP7r63zr4h1yLsCuCWS3M1Cy",
        "solAmount": 0.85,
        "marketCapSol": 29.56,
        "vSolInBondingCurve": 30.85,
        "vTokensInBondingCurve": 1043435980.55,
        "is_mayhem_mode": False,
    }
    token = token_from_pumpportal(payload)
    assert token is not None
    assert token.symbol == "CLUB"
    assert token.initial_buy_sol == 0.85


def test_normalize_ignores_subscription_ack():
    assert token_from_pumpportal({"message": "Successfully subscribed"}) is None


async def test_replay_source_reads_sample_file():
    source = ReplaySource("data/sample_new_tokens.jsonl", delay_seconds=0)
    tokens = [token async for token in source.events()]
    assert len(tokens) >= 5
    assert all(token.mint for token in tokens)
    assert tokens[0].source == "replay"


def test_history_records_decision_and_pnl(tmp_path: Path):
    history = TradeHistory(str(tmp_path / "trades.sqlite"))
    token = make_token()
    history.record_decision("bot-1", Decision("skip", "filtro", token), dry_run=True)
    rows = history.recent_decisions(dry_run=True)
    assert rows[0]["action"] == "skip"
    assert history.realized_pnl_sol("bot-1", dry_run=True) == 0.0
    history.close()


def test_sample_file_is_valid_jsonl():
    path = Path("data/sample_new_tokens.jsonl")
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines
    for line in lines:
        payload = json.loads(line)
        assert payload["txType"] == "create"
        assert payload["mint"]
