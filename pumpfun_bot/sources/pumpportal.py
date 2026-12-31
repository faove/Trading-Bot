"""Live new-token feed from the free PumpPortal subscribeNewToken websocket."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator

import websockets

from pumpfun_bot import messages
from pumpfun_bot.models import NewToken
from pumpfun_bot.sources.base import TokenSource
from pumpfun_bot.sources.normalize import token_from_pumpportal

logger = logging.getLogger(__name__)


class PumpPortalSource(TokenSource):
    name = "pumpportal"

    def __init__(self, ws_url: str, reconnect_seconds: float = 3.0) -> None:
        self.ws_url = ws_url
        self.reconnect_seconds = reconnect_seconds
        self._stopped = asyncio.Event()

    def stop(self) -> None:
        self._stopped.set()

    async def events(self) -> AsyncIterator[NewToken]:
        backoff = self.reconnect_seconds
        while not self._stopped.is_set():
            try:
                logger.info(messages.SOURCE_CONNECTING.format(source=self.name))
                async with websockets.connect(
                    self.ws_url,
                    open_timeout=20,
                    max_size=2**22,
                    ping_interval=20,
                    ping_timeout=20,
                ) as websocket:
                    # One connection only: PumpPortal bans clients that open many sockets.
                    await websocket.send(json.dumps({"method": "subscribeNewToken"}))
                    logger.info(messages.SOURCE_SUBSCRIBED.format(source=self.name))
                    backoff = self.reconnect_seconds
                    async for raw in websocket:
                        if self._stopped.is_set():
                            return
                        token = self._parse_message(raw)
                        if token is not None:
                            yield token
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._stopped.is_set():
                    return
                logger.warning(
                    messages.SOURCE_RECONNECT.format(source=self.name, seconds=backoff)
                    + f" ({type(exc).__name__})"
                )
                try:
                    await asyncio.wait_for(self._stopped.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 30.0)

    def _parse_message(self, raw: str | bytes) -> NewToken | None:
        try:
            payload = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        return token_from_pumpportal(payload)
