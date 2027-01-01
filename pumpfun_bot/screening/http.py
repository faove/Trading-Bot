"""Sequential HTTP helper with exponential backoff on 429 / transient errors."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)


class RateLimitedHttp:
    """Issue GETs one at a time with backoff. Never parallelizes screening calls."""

    def __init__(
        self,
        session: aiohttp.ClientSession | None = None,
        *,
        timeout_seconds: float = 20.0,
        max_retries: int = 5,
        base_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 60.0,
        user_agent: str = "pumpfun-bot-paper-screening/0.1",
    ) -> None:
        self._session = session
        self._owns_session = session is None
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self.max_backoff_seconds = max_backoff_seconds
        self.user_agent = user_agent
        self._lock = asyncio.Lock()

    async def close(self) -> None:
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"User-Agent": self.user_agent, "Accept": "application/json"}
            )
            self._owns_session = True
        return self._session

    async def get_json(self, url: str, *, params: dict[str, Any] | None = None) -> Any:
        async with self._lock:
            return await self._get_json_unlocked(url, params=params)

    async def _get_json_unlocked(
        self, url: str, *, params: dict[str, Any] | None = None
    ) -> Any:
        session = await self._ensure_session()
        timeout = aiohttp.ClientTimeout(total=self.timeout_seconds)
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                async with session.get(url, params=params, timeout=timeout) as response:
                    if response.status == 429 or response.status >= 500:
                        body = await response.text()
                        delay = min(
                            self.max_backoff_seconds,
                            self.base_backoff_seconds * (2**attempt),
                        )
                        retry_after = response.headers.get("Retry-After")
                        if retry_after:
                            try:
                                delay = max(delay, float(retry_after))
                            except ValueError:
                                pass
                        logger.warning(
                            "HTTP %s en %s (intento %s/%s). Reintento en %.1fs. Cuerpo=%s",
                            response.status,
                            url,
                            attempt + 1,
                            self.max_retries + 1,
                            delay,
                            body[:200],
                        )
                        if attempt >= self.max_retries:
                            raise RuntimeError(
                                f"HTTP {response.status} after retries for {url}"
                            )
                        await asyncio.sleep(delay)
                        continue
                    if response.status >= 400:
                        body = await response.text()
                        raise RuntimeError(f"HTTP {response.status} for {url}: {body[:300]}")
                    return await response.json(content_type=None)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_error = exc
                delay = min(
                    self.max_backoff_seconds,
                    self.base_backoff_seconds * (2**attempt),
                )
                logger.warning(
                    "Error de red en %s (intento %s/%s): %s. Reintento en %.1fs",
                    url,
                    attempt + 1,
                    self.max_retries + 1,
                    exc,
                    delay,
                )
                if attempt >= self.max_retries:
                    raise
                await asyncio.sleep(delay)
        if last_error is not None:
            raise last_error
        raise RuntimeError(f"failed to GET {url}")
