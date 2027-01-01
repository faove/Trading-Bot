"""Paper-only trending token screening for pump.fun (no live trades)."""

# Keep imports lazy to avoid circular imports with pumpfun_bot.config.

__all__ = ["PaperScreeningEngine"]


def __getattr__(name: str):
    if name == "PaperScreeningEngine":
        from pumpfun_bot.screening.engine import PaperScreeningEngine

        return PaperScreeningEngine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
