"""Normalize PumpPortal and on-chain create payloads into NewToken."""

from __future__ import annotations

import logging
from typing import Any

from pumpfun_bot.curve import (
    SYSTEM_PROGRAM_ID,
    bonding_curve_pda,
    is_native_sol_quote_mint,
    market_cap_from_reserves,
)
from pumpfun_bot.models import NewToken

logger = logging.getLogger(__name__)

# Addresses that must never be treated as the newly created token mint.
KNOWN_NON_TOKEN_MINTS = {
    SYSTEM_PROGRAM_ID,
    "So11111111111111111111111111111111111111112",  # WSOL
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
    "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL",
    "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P",  # pump.fun program
    "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA",  # PumpSwap AMM
    "pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn",  # PUMP quote mint
    "ComputeBudget111111111111111111111111111111",
}


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_pubkey(value: Any) -> str:
    return str(value or "").strip()


def extract_token_mint(payload: dict[str, Any]) -> str | None:
    """Pick the newly created token mint; never the quote mint / known programs."""
    quote_mint = _as_pubkey(payload.get("quoteMint") or payload.get("quote_mint"))
    candidates = [
        payload.get("tokenMint"),
        payload.get("baseMint"),
        payload.get("coinMint"),
        payload.get("mint"),
    ]
    for raw in candidates:
        mint = _as_pubkey(raw)
        if not mint:
            continue
        if quote_mint and mint == quote_mint:
            continue
        if mint in KNOWN_NON_TOKEN_MINTS:
            continue
        if is_native_sol_quote_mint(mint):
            continue
        return mint
    return None


def verify_bonding_curve_for_mint(mint: str, bonding_curve: str) -> bool:
    if not mint:
        return False
    if not bonding_curve:
        return True
    try:
        return bonding_curve_pda(mint) == bonding_curve
    except Exception:
        return False


def token_from_pumpportal(payload: dict[str, Any]) -> NewToken | None:
    if str(payload.get("txType") or "").lower() != "create":
        return None
    mint = extract_token_mint(payload)
    if not mint:
        logger.warning(
            "PumpPortal create sin mint de token válido (quoteMint=%s mint=%s)",
            payload.get("quoteMint") or payload.get("quote_mint"),
            payload.get("mint"),
        )
        return None
    bonding_curve = _as_pubkey(payload.get("bondingCurveKey") or payload.get("bonding_curve"))
    if bonding_curve and not verify_bonding_curve_for_mint(mint, bonding_curve):
        logger.warning(
            "PumpPortal create mint/curve mismatch: mint=%s curve=%s expected=%s",
            mint,
            bonding_curve,
            bonding_curve_pda(mint),
        )
        return None
    if not bonding_curve:
        bonding_curve = bonding_curve_pda(mint)

    virtual_sol = _as_float(payload.get("vSolInBondingCurve"))
    if virtual_sol <= 0:
        # create_v2 may expose quote reserves under a different key.
        virtual_sol = _as_float(payload.get("vQuoteInBondingCurve"))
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
        bonding_curve=bonding_curve,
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
    mint = _as_pubkey(parsed.get("mint"))
    if not mint or mint in KNOWN_NON_TOKEN_MINTS:
        return None
    bonding_curve = _as_pubkey(parsed.get("bonding_curve"))
    if bonding_curve and not verify_bonding_curve_for_mint(mint, bonding_curve):
        logger.warning(
            "CreateEvent mint/curve mismatch: mint=%s curve=%s",
            mint,
            bonding_curve,
        )
        return None
    if not bonding_curve:
        bonding_curve = bonding_curve_pda(mint)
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
        bonding_curve=bonding_curve,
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
