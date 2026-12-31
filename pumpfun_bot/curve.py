"""Pump.fun bonding-curve math, PDA derivation, and account decoding."""

from __future__ import annotations

import base64
import struct
from typing import Optional

from solders.pubkey import Pubkey

from pumpfun_bot.models import CurveQuote

PUMP_PROGRAM_ID = Pubkey.from_string("6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P")
CREATE_EVENT_DISCRIMINATOR = bytes([27, 114, 169, 77, 222, 235, 99, 118])
TOKEN_DECIMALS = 6
SOL_DECIMALS = 9
PUMP_FEE_BPS = 100  # 1% bonding-curve fee from the public program docs
DEFAULT_TOKEN_SUPPLY = 1_000_000_000.0


def bonding_curve_pda(mint: str) -> str:
    mint_key = Pubkey.from_string(mint)
    pda, _bump = Pubkey.find_program_address([b"bonding-curve", bytes(mint_key)], PUMP_PROGRAM_ID)
    return str(pda)


def decode_curve_account(data: bytes, mint: str) -> CurveQuote:
    if len(data) < 49:
        raise ValueError("bonding curve account is too short")
    virtual_token, virtual_sol, real_token, real_sol, supply = struct.unpack_from("<QQQQQ", data, 8)
    complete = bool(data[48])
    token_reserves = virtual_token / 10**TOKEN_DECIMALS
    sol_reserves = virtual_sol / 10**SOL_DECIMALS
    supply_tokens = supply / 10**TOKEN_DECIMALS
    price = (sol_reserves / token_reserves) if token_reserves else 0.0
    market_cap = price * (supply_tokens or DEFAULT_TOKEN_SUPPLY)
    return CurveQuote(
        mint=mint,
        virtual_sol_reserves=sol_reserves,
        virtual_token_reserves=token_reserves,
        real_sol_reserves=real_sol / 10**SOL_DECIMALS,
        real_token_reserves=real_token / 10**TOKEN_DECIMALS,
        token_total_supply=supply_tokens,
        complete=complete,
        price_sol=price,
        market_cap_sol=market_cap,
    )


def decode_curve_account_base64(encoded: str, mint: str) -> CurveQuote:
    return decode_curve_account(base64.b64decode(encoded), mint)


def quote_from_ui_reserves(
    mint: str,
    virtual_sol: float,
    virtual_tokens: float,
    supply_tokens: float = DEFAULT_TOKEN_SUPPLY,
    complete: bool = False,
) -> CurveQuote:
    price = (virtual_sol / virtual_tokens) if virtual_tokens else 0.0
    return CurveQuote(
        mint=mint,
        virtual_sol_reserves=virtual_sol,
        virtual_token_reserves=virtual_tokens,
        real_sol_reserves=max(virtual_sol - 30.0, 0.0),
        real_token_reserves=0.0,
        token_total_supply=supply_tokens or DEFAULT_TOKEN_SUPPLY,
        complete=complete,
        price_sol=price,
        market_cap_sol=price * (supply_tokens or DEFAULT_TOKEN_SUPPLY),
    )


def _apply_fee(amount: int, fee_bps: int = PUMP_FEE_BPS) -> int:
    return amount - (amount * fee_bps // 10_000)


def simulate_buy_tokens(
    virtual_sol_reserves: float,
    virtual_token_reserves: float,
    sol_in: float,
    fee_bps: int = PUMP_FEE_BPS,
) -> tuple[float, float]:
    """Return (tokens_out, average_price_sol) for a SOL buy against virtual reserves."""
    if sol_in <= 0 or virtual_sol_reserves <= 0 or virtual_token_reserves <= 0:
        return 0.0, 0.0
    v_sol = int(round(virtual_sol_reserves * 10**SOL_DECIMALS))
    v_tok = int(round(virtual_token_reserves * 10**TOKEN_DECIMALS))
    lamports_in = int(round(sol_in * 10**SOL_DECIMALS))
    net_in = _apply_fee(lamports_in, fee_bps)
    if net_in <= 0:
        return 0.0, 0.0
    new_v_sol = v_sol + net_in
    new_v_tok = (v_sol * v_tok) // new_v_sol
    tokens_raw = max(v_tok - new_v_tok, 0)
    tokens_out = tokens_raw / 10**TOKEN_DECIMALS
    avg_price = (sol_in / tokens_out) if tokens_out else 0.0
    return tokens_out, avg_price


def simulate_sell_sol(
    virtual_sol_reserves: float,
    virtual_token_reserves: float,
    token_amount: float,
    fee_bps: int = PUMP_FEE_BPS,
) -> float:
    """Return SOL received after fee for selling token_amount into the curve."""
    if token_amount <= 0 or virtual_sol_reserves <= 0 or virtual_token_reserves <= 0:
        return 0.0
    v_sol = int(round(virtual_sol_reserves * 10**SOL_DECIMALS))
    v_tok = int(round(virtual_token_reserves * 10**TOKEN_DECIMALS))
    tokens_in = int(round(token_amount * 10**TOKEN_DECIMALS))
    if tokens_in <= 0:
        return 0.0
    new_v_tok = v_tok + tokens_in
    new_v_sol = (v_sol * v_tok) // new_v_tok
    gross = max(v_sol - new_v_sol, 0)
    net = _apply_fee(gross, fee_bps)
    return net / 10**SOL_DECIMALS


def market_cap_from_reserves(virtual_sol: float, virtual_tokens: float, supply: float) -> float:
    if virtual_tokens <= 0:
        return 0.0
    return (virtual_sol / virtual_tokens) * (supply or DEFAULT_TOKEN_SUPPLY)


def read_borsh_string(buf: bytes, offset: int) -> tuple[str, int]:
    if offset + 4 > len(buf):
        raise ValueError("truncated string length")
    (length,) = struct.unpack_from("<I", buf, offset)
    offset += 4
    end = offset + length
    if end > len(buf):
        raise ValueError("truncated string body")
    text = buf[offset:end].decode("utf-8", errors="replace")
    return text, end


def parse_create_event(data: bytes) -> Optional[dict]:
    """Decode a pump.fun CreateEvent from Anchor Program data bytes."""
    if len(data) < 8 or data[:8] != CREATE_EVENT_DISCRIMINATOR:
        return None
    offset = 8
    name, offset = read_borsh_string(data, offset)
    symbol, offset = read_borsh_string(data, offset)
    uri, offset = read_borsh_string(data, offset)
    if offset + 32 * 4 + 8 + 32 > len(data):
        return None
    mint = str(Pubkey.from_bytes(data[offset : offset + 32]))
    offset += 32
    bonding_curve = str(Pubkey.from_bytes(data[offset : offset + 32]))
    offset += 32
    user = str(Pubkey.from_bytes(data[offset : offset + 32]))
    offset += 32
    creator = str(Pubkey.from_bytes(data[offset : offset + 32]))
    offset += 32
    timestamp = struct.unpack_from("<q", data, offset)[0]
    offset += 8
    virtual_token, virtual_sol, real_token, supply = struct.unpack_from("<QQQQ", data, offset)
    offset += 32

    is_mayhem = False
    # Later program versions append extra fields. A trailing bool of 0/1 after an
    # optional pubkey is treated as is_mayhem_mode when present.
    remaining = data[offset:]
    if len(remaining) >= 33 and remaining[32] in (0, 1):
        is_mayhem = bool(remaining[32])
    elif len(remaining) >= 1 and remaining[0] in (0, 1) and len(remaining) < 32:
        is_mayhem = bool(remaining[0])

    v_sol_ui = virtual_sol / 10**SOL_DECIMALS
    v_tok_ui = virtual_token / 10**TOKEN_DECIMALS
    supply_ui = supply / 10**TOKEN_DECIMALS
    return {
        "name": name,
        "symbol": symbol,
        "uri": uri,
        "mint": mint,
        "bonding_curve": bonding_curve,
        "user": user,
        "creator": creator,
        "timestamp": timestamp,
        "virtual_token_reserves": v_tok_ui,
        "virtual_sol_reserves": v_sol_ui,
        "real_token_reserves": real_token / 10**TOKEN_DECIMALS,
        "token_total_supply": supply_ui,
        "market_cap_sol": market_cap_from_reserves(v_sol_ui, v_tok_ui, supply_ui),
        "is_mayhem_mode": is_mayhem,
    }
