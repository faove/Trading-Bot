"""Replay recorded PumpPortal create events from a JSONL file."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from pathlib import Path

from pumpfun_bot import messages
from pumpfun_bot.models import NewToken
from pumpfun_bot.sources.base import TokenSource
from pumpfun_bot.sources.normalize import token_from_pumpportal

logger = logging.getLogger(__name__)


class ReplaySource(TokenSource):
    name = "replay"

    def __init__(self, path: str, delay_seconds: float = 0.0) -> None:
        self.path = Path(path)
        self.delay_seconds = delay_seconds
        self._stopped = asyncio.Event()

    def stop(self) -> None:
        self._stopped.set()

    async def events(self) -> AsyncIterator[NewToken]:
        if not self.path.exists():
            raise FileNotFoundError(f"replay file not found: {self.path}")
        lines = [line.strip() for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        logger.info(messages.SOURCE_REPLAY.format(count=len(lines), path=self.path))
        for line in lines:
            if self._stopped.is_set():
                return
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            token = token_from_pumpportal(payload)
            if token is None:
                continue
            token.source = "replay"
            yield token
            if self.delay_seconds > 0:
                try:
                    await asyncio.wait_for(self._stopped.wait(), timeout=self.delay_seconds)
                except asyncio.TimeoutError:
                    pass
        logger.info(messages.REPLAY_DONE)
