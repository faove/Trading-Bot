"""Normalize PumpPortal and on-chain create payloads into NewToken."""

from __future__ import annotations

from typing import Any

from pumpfun_bot.curve import market_cap_from_reserves
from pumpfun_bot.models import NewToken


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def token_from_pumpportal(payload: dict[str, Any]) -> NewToken | None:
    if str(payload.get("txType") or "").lower() != "create":
        return None
    mint = str(payload.get("mint") or "").strip()
    if not mint:
        return None
    virtual_sol = _as_float(payload.get("vSolInBondingCurve"))
    virtual_tokens = _as_float(payload.get("vTokensInBondingCurve"))
    market_cap = _as_float(payload.get("marketCapSol"))
    if market_cap <= 0:
        market_cap = market_cap_from_reserves(virtual_sol, virtual_tokens, 1_000_000_000.0)
    return NewToken(
        mint=mint,
        name=str(payload.get("name") or ""),
        symbol=str(payload.get("symbol") or ""),
        creator=str(payload.get("traderPublicKey") or payload.get("creator") or ""),
        signature=str(payload.get("signature") or ""),
        uri=str(payload.get("uri") or ""),
        bonding_curve=str(payload.get("bondingCurveKey") or ""),
        initial_buy_sol=_as_float(payload.get("solAmount")),
        initial_buy_tokens=_as_float(payload.get("initialBuy")),
        market_cap_sol=market_cap,
        virtual_sol_reserves=virtual_sol,
        virtual_token_reserves=virtual_tokens,
        is_mayhem_mode=bool(payload.get("is_mayhem_mode") or payload.get("isMayhemMode")),
        pool=str(payload.get("pool") or "pump"),
        source="pumpportal",
        raw=payload,
    )


def token_from_create_event(parsed: dict[str, Any], signature: str = "") -> NewToken | None:
    mint = str(parsed.get("mint") or "").strip()
    if not mint:
        return None
    virtual_sol = _as_float(parsed.get("virtual_sol_reserves"))
    virtual_tokens = _as_float(parsed.get("virtual_token_reserves"))
    supply = _as_float(parsed.get("token_total_supply"), 1_000_000_000.0)
    market_cap = _as_float(parsed.get("market_cap_sol"))
    if market_cap <= 0:
        market_cap = market_cap_from_reserves(virtual_sol, virtual_tokens, supply)
    return NewToken(
        mint=mint,
        name=str(parsed.get("name") or ""),
        symbol=str(parsed.get("symbol") or ""),
        creator=str(parsed.get("creator") or parsed.get("user") or ""),
        signature=signature,
        uri=str(parsed.get("uri") or ""),
        bonding_curve=str(parsed.get("bonding_curve") or ""),
        initial_buy_sol=0.0,
        initial_buy_tokens=0.0,
        market_cap_sol=market_cap,
        virtual_sol_reserves=virtual_sol,
        virtual_token_reserves=virtual_tokens,
        is_mayhem_mode=bool(parsed.get("is_mayhem_mode")),
        pool="pump",
        source="solana_logs",
        raw=parsed,
    )
