from aiohttp.test_utils import TestClient, TestServer

from pumpfun_bot.dashboard.server import create_app
from pumpfun_bot.dashboard_state import DashboardState
from pumpfun_bot.models import FeedItem
from pumpfun_bot.sol_usdt import SolUsdtQuote


async def test_dashboard_snapshot_and_index():
    state = DashboardState()
    state.register_bot(
        {
            "id": "pumpfun-launch-1",
            "name": "Cazador de lanzamientos",
            "strategy": "launch_sniper",
            "status": "en_ejecucion",
            "dry_run": True,
            "realized_pnl_sol": 0.001,
            "unrealized_pnl_sol": -0.0002,
        }
    )
    state.add_feed(
        FeedItem(
            ts="2026-12-31T12:00:00+00:00",
            bot_id="pumpfun-launch-1",
            mint="mint",
            name="Cat",
            symbol="CAT",
            creator="creator",
            action="skip",
            reason="filtro",
            market_cap_sol=28.0,
            initial_buy_sol=0.1,
            dry_run=True,
        )
    )
    app = create_app(state)
    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        index = await client.get("/")
        assert index.status == 200
        html = await index.text()
        assert "Panel de trading pump.fun" in html
        assert "DRY_RUN" in html
        assert "SOL/USDT" in html

        snapshot = await client.get("/api/snapshot")
        assert snapshot.status == 200
        payload = await snapshot.json()
        assert payload["dry_run"] is True
        assert payload["bots"][0]["id"] == "pumpfun-launch-1"
        assert payload["feed"][0]["symbol"] == "CAT"
        assert payload["totals"]["bots"] == 1
        assert payload["sol_price"]["available"] is False
    finally:
        await client.close()


async def test_dashboard_snapshot_includes_sol_usdt_price():
    state = DashboardState()
    state.register_bot(
        {
            "id": "pumpfun-launch-1",
            "name": "Cazador",
            "strategy": "launch_sniper",
            "status": "en_ejecucion",
            "dry_run": True,
            "realized_pnl_sol": 0.02,
            "unrealized_pnl_sol": 0.001,
        }
    )
    state.set_sol_price(
        SolUsdtQuote(
            usdt=180.0,
            available=True,
            source="binance",
            updated_at="2026-12-31T12:00:00+00:00",
        )
    )
    app = create_app(state)
    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        snapshot = await client.get("/api/snapshot")
        assert snapshot.status == 200
        payload = await snapshot.json()
        assert payload["sol_price"]["available"] is True
        assert payload["sol_price"]["usdt"] == 180.0
        assert payload["sol_price"]["source"] == "binance"
        assert payload["totals"]["total_pnl_sol"] == 0.021
    finally:
        await client.close()
