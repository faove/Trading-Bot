"""Fallback live feed: Solana logsSubscribe on the pump.fun program."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import AsyncIterator

import websockets

from pumpfun_bot import messages
from pumpfun_bot.curve import parse_create_event
from pumpfun_bot.models import NewToken
from pumpfun_bot.sources.base import TokenSource
from pumpfun_bot.sources.normalize import token_from_create_event

logger = logging.getLogger(__name__)

PUMP_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
CREATE_LOG = "Program log: Instruction: Create"
CREATE_V2_LOG = "Program log: Instruction: CreateV2"


class SolanaLogsSource(TokenSource):
    name = "solana_logs"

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
                    max_size=2**23,
                    ping_interval=20,
                    ping_timeout=20,
                ) as websocket:
                    await websocket.send(
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "logsSubscribe",
                                "params": [
                                    {"mentions": [PUMP_PROGRAM]},
                                    {"commitment": "confirmed"},
                                ],
                            }
                        )
                    )
                    logger.info(messages.SOURCE_SUBSCRIBED.format(source=self.name))
                    backoff = self.reconnect_seconds
                    async for raw in websocket:
                        if self._stopped.is_set():
                            return
                        token = self._parse_notification(raw)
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

    def _parse_notification(self, raw: str | bytes) -> NewToken | None:
        try:
            payload = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None
        if payload.get("method") != "logsNotification":
            return None
        value = ((payload.get("params") or {}).get("result") or {}).get("value") or {}
        if value.get("err"):
            return None
        logs = value.get("logs") or []
        if CREATE_LOG not in logs and CREATE_V2_LOG not in logs:
            return None
        signature = str(value.get("signature") or "")
        for line in logs:
            if "Program data: " not in line:
                continue
            encoded = line.split("Program data: ", 1)[1].strip()
            try:
                decoded = base64.b64decode(encoded)
            except Exception:
                continue
            parsed = parse_create_event(decoded)
            if parsed:
                return token_from_create_event(parsed, signature=signature)
        return None
