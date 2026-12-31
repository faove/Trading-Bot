from __future__ import annotations

import aiohttp
import pytest

from pumpfun_bot.sol_usdt import SolUsdtPriceFeed, SolUsdtQuote


class FakeResponse:
    def __init__(self, payload, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise aiohttp.ClientError(f"HTTP {self.status}")

    async def json(self, content_type=None):
        return self._payload


class FakeSession:
    def __init__(self, routes: dict[str, FakeResponse]) -> None:
        self.routes = routes
        self.closed = False
        self.calls: list[str] = []

    def get(self, url, timeout=None):
        self.calls.append(url)
        for prefix, response in self.routes.items():
            if url.startswith(prefix) or prefix in url:
                return response
        return FakeResponse({}, status=404)


@pytest.mark.asyncio
async def test_binance_price_success():
    session = FakeSession(
        {
            "api.binance.com": FakeResponse({"symbol": "SOLUSDT", "price": "185.25"}),
        }
    )
    feed = SolUsdtPriceFeed(session=session, refresh_seconds=60)
    quote = await feed.refresh()
    assert quote.available is True
    assert quote.usdt == pytest.approx(185.25)
    assert quote.source == "binance"
    assert quote.updated_at
    cached = await feed.get_quote()
    assert cached.usdt == pytest.approx(185.25)
    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_fallback_to_coingecko_when_binance_fails():
    session = FakeSession(
        {
            "api.binance.com": FakeResponse({}, status=503),
            "api.coingecko.com": FakeResponse({"solana": {"usd": 190.5}}),
        }
    )
    feed = SolUsdtPriceFeed(session=session, refresh_seconds=60)
    quote = await feed.refresh()
    assert quote.available is True
    assert quote.usdt == pytest.approx(190.5)
    assert quote.source == "coingecko"


@pytest.mark.asyncio
async def test_fallback_to_jupiter_when_others_fail():
    session = FakeSession(
        {
            "api.binance.com": FakeResponse({}, status=500),
            "api.coingecko.com": FakeResponse({}, status=500),
            "api.jup.ag": FakeResponse(
                {
                    "data": {
                        "So11111111111111111111111111111111111111112": {"price": "177.1"}
                    }
                }
            ),
        }
    )
    feed = SolUsdtPriceFeed(session=session, refresh_seconds=60)
    quote = await feed.refresh()
    assert quote.available is True
    assert quote.usdt == pytest.approx(177.1)
    assert quote.source == "jupiter"


@pytest.mark.asyncio
async def test_all_sources_fail_marks_unavailable():
    session = FakeSession(
        {
            "api.binance.com": FakeResponse({}, status=500),
            "api.coingecko.com": FakeResponse({}, status=500),
            "api.jup.ag": FakeResponse({}, status=500),
        }
    )
    feed = SolUsdtPriceFeed(session=session, refresh_seconds=60)
    quote = await feed.refresh()
    assert quote.available is False
    assert quote.usdt is None
    assert quote.error
    assert isinstance(quote.to_dict(), dict)


def test_quote_dict_shape():
    quote = SolUsdtQuote(usdt=100.0, available=True, source="binance", updated_at="t")
    payload = quote.to_dict()
    assert payload["available"] is True
    assert payload["usdt"] == 100.0
