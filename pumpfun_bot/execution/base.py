"""Executor interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from pumpfun_bot.models import CurveQuote, Fill, NewToken, Position


class Executor(ABC):
    dry_run: bool

    @abstractmethod
    async def buy(self, token: NewToken, amount_sol: float, quote: CurveQuote | None) -> Fill:
        raise NotImplementedError

    @abstractmethod
    async def sell(
        self,
        position: Position,
        quote: CurveQuote | None,
        *,
        pool: str | None = None,
    ) -> Fill:
        raise NotImplementedError
