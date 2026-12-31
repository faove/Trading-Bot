"""Abstract async source of newly launched tokens."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from pumpfun_bot.models import NewToken


class TokenSource(ABC):
    name: str

    @abstractmethod
    async def events(self) -> AsyncIterator[NewToken]:
        raise NotImplementedError
        yield  # pragma: no cover
