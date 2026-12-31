"""Parse confirmed Solana transaction meta into trade amounts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

LAMPORTS_PER_SOL = 1_000_000_000
# PumpPortal local trade API documents a 0.5% platform fee per trade.
PUMPPORTAL_FEE_BPS = 50


@dataclass
class ParsedTradeAmounts:
    amount_sol: float
    token_amount: float
    price_sol: float
    fee_sol: float
    platform_fee_sol: float
    estimated: bool
    wallet_sol_delta: float = 0.0


def _account_keys(tx: dict[str, Any]) -> list[str]:
    message = ((tx.get("transaction") or {}).get("message") or {})
    keys = message.get("accountKeys") or []
    out: list[str] = []
    for key in keys:
        if isinstance(key, str):
            out.append(key)
        elif isinstance(key, dict):
            pubkey = key.get("pubkey") or key.get("publicKey")
            if pubkey:
                out.append(str(pubkey))
    return out


def _token_ui_amount(entry: dict[str, Any] | None) -> float:
    if not entry:
        return 0.0
    ui = ((entry.get("uiTokenAmount") or {}).get("uiAmount"))
    if ui is None:
        amount = (entry.get("uiTokenAmount") or {}).get("uiAmountString")
        try:
            return float(amount or 0.0)
        except (TypeError, ValueError):
            return 0.0
    try:
        return float(ui)
    except (TypeError, ValueError):
        return 0.0


def _token_delta(
    meta: dict[str, Any],
    *,
    wallet: str,
    mint: str,
) -> float | None:
    pre = meta.get("preTokenBalances") or []
    post = meta.get("postTokenBalances") or []

    def match(rows: list[Any]) -> dict[str, Any] | None:
        for row in rows:
            if not isinstance(row, dict):
                continue
            if str(row.get("mint") or "") != mint:
                continue
            owner = str(row.get("owner") or "")
            if owner and owner != wallet:
                continue
            return row
        return None

    pre_row = match(pre)
    post_row = match(post)
    if pre_row is None and post_row is None:
        return None
    return _token_ui_amount(post_row) - _token_ui_amount(pre_row)


def parse_confirmed_trade(
    tx: dict[str, Any] | None,
    *,
    wallet: str,
    mint: str,
    side: str,
    fallback_sol: float,
    fallback_tokens: float,
) -> ParsedTradeAmounts:
    """Derive SOL/token amounts from a confirmed getTransaction result."""
    estimated_platform = abs(float(fallback_sol or 0.0)) * (PUMPPORTAL_FEE_BPS / 10_000.0)
    if not tx or not isinstance(tx, dict):
        price = (fallback_sol / fallback_tokens) if fallback_tokens else 0.0
        return ParsedTradeAmounts(
            amount_sol=float(fallback_sol or 0.0),
            token_amount=float(fallback_tokens or 0.0),
            price_sol=price,
            fee_sol=0.0,
            platform_fee_sol=estimated_platform,
            estimated=True,
        )

    meta = tx.get("meta") or {}
    if meta.get("err") is not None:
        price = (fallback_sol / fallback_tokens) if fallback_tokens else 0.0
        return ParsedTradeAmounts(
            amount_sol=float(fallback_sol or 0.0),
            token_amount=float(fallback_tokens or 0.0),
            price_sol=price,
            fee_sol=float(meta.get("fee") or 0) / LAMPORTS_PER_SOL,
            platform_fee_sol=estimated_platform,
            estimated=True,
        )

    keys = _account_keys(tx)
    try:
        index = keys.index(wallet)
    except ValueError:
        index = 0 if keys else -1

    pre_balances = meta.get("preBalances") or []
    post_balances = meta.get("postBalances") or []
    fee_lamports = int(meta.get("fee") or 0)
    fee_sol = fee_lamports / LAMPORTS_PER_SOL

    wallet_delta = 0.0
    have_sol = False
    if index >= 0 and index < len(pre_balances) and index < len(post_balances):
        wallet_delta = (int(post_balances[index]) - int(pre_balances[index])) / LAMPORTS_PER_SOL
        have_sol = True

    token_delta = _token_delta(meta, wallet=wallet, mint=mint)

    if side == "buy":
        amount_sol = abs(wallet_delta) if have_sol and wallet_delta < 0 else float(fallback_sol or 0.0)
        token_amount = (
            abs(token_delta)
            if token_delta is not None and token_delta > 0
            else float(fallback_tokens or 0.0)
        )
        sol_estimated = not (have_sol and wallet_delta < 0)
        token_estimated = not (token_delta is not None and token_delta > 0)
    else:
        amount_sol = wallet_delta if have_sol and wallet_delta > 0 else float(fallback_sol or 0.0)
        token_amount = (
            abs(token_delta)
            if token_delta is not None and token_delta < 0
            else float(fallback_tokens or 0.0)
        )
        sol_estimated = not (have_sol and wallet_delta > 0)
        token_estimated = not (token_delta is not None and token_delta < 0)

    estimated = sol_estimated or token_estimated
    # Wallet SOL delta already includes network/priority fees and PumpPortal cuts.
    # Keep an explicit platform-fee estimate for transparency when amounts are real.
    platform_fee_sol = (
        abs(float(amount_sol or 0.0)) * (PUMPPORTAL_FEE_BPS / 10_000.0)
        if not estimated
        else estimated_platform
    )
    price = (amount_sol / token_amount) if token_amount else 0.0
    return ParsedTradeAmounts(
        amount_sol=float(amount_sol or 0.0),
        token_amount=float(token_amount or 0.0),
        price_sol=float(price or 0.0),
        fee_sol=float(fee_sol),
        platform_fee_sol=float(platform_fee_sol),
        estimated=estimated,
        wallet_sol_delta=float(wallet_delta),
    )
