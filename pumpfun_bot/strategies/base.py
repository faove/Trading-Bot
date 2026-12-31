"""Strategy interface so more bots can be added later."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from pumpfun_bot.config import AppConfig
from pumpfun_bot.models import Decision, NewToken, Position


@dataclass
class StrategyContext:
    config: AppConfig
    open_positions: list[Position]


class Strategy(ABC):
    name: str

    @abstractmethod
    def decide(self, token: NewToken, context: StrategyContext) -> Decision:
        raise NotImplementedError
