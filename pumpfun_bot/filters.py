"""Configurable pre-buy filters for newly launched tokens."""

from __future__ import annotations

from pumpfun_bot.config import FilterConfig
from pumpfun_bot.models import NewToken


def _contains_any(text: str, keywords: list[str]) -> bool:
    haystack = text.lower()
    return any(keyword.lower() in haystack for keyword in keywords if keyword)


def evaluate_filters(token: NewToken, filters: FilterConfig) -> str | None:
    """Return a Spanish skip reason, or None if the token passes."""
    if not token.mint:
        return "mint vacío"
    if filters.creator_blocklist and token.creator in set(filters.creator_blocklist):
        return "creador en la lista de bloqueo"
    if token.market_cap_sol < filters.min_market_cap_sol:
        return (
            f"market cap inicial {token.market_cap_sol:.4f} SOL "
            f"< mínimo {filters.min_market_cap_sol:.4f} SOL"
        )
    if filters.max_market_cap_sol and token.market_cap_sol > filters.max_market_cap_sol:
        return (
            f"market cap inicial {token.market_cap_sol:.4f} SOL "
            f"> máximo {filters.max_market_cap_sol:.4f} SOL"
        )
    if token.virtual_sol_reserves < filters.min_virtual_sol_reserves:
        return (
            f"liquidez virtual {token.virtual_sol_reserves:.4f} SOL "
            f"< mínimo {filters.min_virtual_sol_reserves:.4f} SOL"
        )
    if token.initial_buy_sol < filters.min_initial_buy_sol:
        return (
            f"compra inicial {token.initial_buy_sol:.4f} SOL "
            f"< mínimo {filters.min_initial_buy_sol:.4f} SOL"
        )
    if filters.max_initial_buy_sol and token.initial_buy_sol > filters.max_initial_buy_sol:
        return (
            f"compra inicial {token.initial_buy_sol:.4f} SOL "
            f"> máximo {filters.max_initial_buy_sol:.4f} SOL"
        )
    if filters.skip_mayhem_mode and token.is_mayhem_mode:
        return "token en modo mayhem"
    if filters.name_keywords_include and not _contains_any(token.name, filters.name_keywords_include):
        return "el nombre no contiene las palabras clave requeridas"
    if filters.symbol_keywords_include and not _contains_any(
        token.symbol, filters.symbol_keywords_include
    ):
        return "el símbolo no contiene las palabras clave requeridas"
    if filters.name_keywords_exclude and _contains_any(token.name, filters.name_keywords_exclude):
        return "el nombre contiene una palabra clave excluida"
    if filters.symbol_keywords_exclude and _contains_any(
        token.symbol, filters.symbol_keywords_exclude
    ):
        return "el símbolo contiene una palabra clave excluida"
    return None
