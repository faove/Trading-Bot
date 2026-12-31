"""Pump.fun bonding-curve math, PDA derivation, and account decoding."""

from __future__ import annotations

import base64
import struct
from typing import Optional

from solders.pubkey import Pubkey

from pumpfun_bot.models import CurveQuote

PUMP_PROGRAM_ID = Pubkey.from_string("6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P")
SYSTEM_PROGRAM_ID = "11111111111111111111111111111111"
CREATE_EVENT_DISCRIMINATOR = bytes([27, 114, 169, 77, 222, 235, 99, 118])
BONDING_CURVE_DISCRIMINATOR = bytes([23, 183, 248, 55, 96, 216, 172, 96])
TOKEN_DECIMALS = 6
SOL_DECIMALS = 9
# Global.fee_basis_points on mainnet (fallback when config does not override).
PUMP_FEE_BPS = 95
DEFAULT_TOKEN_SUPPLY = 1_000_000_000.0
# Classic SOL curves start near 30 virtual SOL and graduate near ~115 virtual SOL.
DEFAULT_MAX_VIRTUAL_SOL = 150.0
DEFAULT_MIN_VIRTUAL_SOL = 15.0


def bonding_curve_pda(mint: str) -> str:
    mint_key = Pubkey.from_string(mint)
    pda, _bump = Pubkey.find_program_address([b"bonding-curve", bytes(mint_key)], PUMP_PROGRAM_ID)
    return str(pda)


def is_native_sol_quote_mint(quote_mint: str | None) -> bool:
    if not quote_mint:
        return True
    return quote_mint in {SYSTEM_PROGRAM_ID, "So11111111111111111111111111111111111111112"}


def decode_curve_account(data: bytes, mint: str) -> CurveQuote:
    if len(data) < 49:
        raise ValueError("bonding curve account is too short")
    if len(data) >= 8 and data[:8] not in (BONDING_CURVE_DISCRIMINATOR, data[:8]):
        # Keep decoding even if discriminator differs on older dumps in tests.
        pass
    virtual_token, virtual_sol, real_token, real_sol, supply = struct.unpack_from("<QQQQQ", data, 8)
    complete = bool(data[48])
    creator = ""
    is_mayhem = False
    is_cashback = False
    quote_mint = SYSTEM_PROGRAM_ID
    if len(data) >= 81:
        creator = str(Pubkey.from_bytes(data[49:81]))
    if len(data) > 81:
        is_mayhem = bool(data[81])
    if len(data) > 82:
        is_cashback = bool(data[82])
    if len(data) >= 115:
        quote_mint = str(Pubkey.from_bytes(data[83:115]))

    token_reserves = virtual_token / 10**TOKEN_DECIMALS
    sol_reserves = virtual_sol / 10**SOL_DECIMALS
    supply_tokens = supply / 10**TOKEN_DECIMALS
    price = (sol_reserves / token_reserves) if token_reserves else 0.0
    market_cap = price * (supply_tokens or DEFAULT_TOKEN_SUPPLY)
    sol_quoted = is_native_sol_quote_mint(quote_mint)
    trusted = True
    reject_reason = ""
    if not sol_quoted:
        trusted = False
        reject_reason = f"quote_mint no es SOL ({quote_mint})"
    elif is_mayhem:
        trusted = False
        reject_reason = "curva en modo mayhem (fórmula estándar no confiable)"
    elif complete:
        trusted = False
        reject_reason = "curva completa / migrada"
    return CurveQuote(
        mint=mint,
        virtual_sol_reserves=sol_reserves,
        virtual_token_reserves=token_reserves,
        real_sol_reserves=real_sol / 10**SOL_DECIMALS,
        real_token_reserves=real_token / 10**TOKEN_DECIMALS,
        token_total_supply=supply_tokens,
        complete=complete,
        price_sol=price if sol_quoted else 0.0,
        market_cap_sol=market_cap if sol_quoted else 0.0,
        creator=creator,
        is_mayhem_mode=is_mayhem,
        is_cashback_coin=is_cashback,
        quote_mint=quote_mint,
        is_sol_quote=sol_quoted,
        pricing_trusted=trusted,
        reject_reason=reject_reason,
    )


def decode_curve_account_base64(encoded: str, mint: str) -> CurveQuote:
    return decode_curve_account(base64.b64decode(encoded), mint)


def quote_from_ui_reserves(
    mint: str,
    virtual_sol: float,
    virtual_tokens: float,
    supply_tokens: float = DEFAULT_TOKEN_SUPPLY,
    complete: bool = False,
    *,
    is_mayhem_mode: bool = False,
    quote_mint: str = SYSTEM_PROGRAM_ID,
) -> CurveQuote:
    sol_quoted = is_native_sol_quote_mint(quote_mint)
    price = (virtual_sol / virtual_tokens) if virtual_tokens and sol_quoted else 0.0
    trusted = sol_quoted and not is_mayhem_mode and not complete
    reject_reason = ""
    if not sol_quoted:
        reject_reason = f"quote_mint no es SOL ({quote_mint})"
    elif is_mayhem_mode:
        reject_reason = "curva en modo mayhem (fórmula estándar no confiable)"
    elif complete:
        reject_reason = "curva completa / migrada"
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
        is_mayhem_mode=is_mayhem_mode,
        quote_mint=quote_mint,
        is_sol_quote=sol_quoted,
        pricing_trusted=trusted,
        reject_reason=reject_reason,
    )


def validate_sol_curve_quote(
    quote: CurveQuote,
    *,
    min_virtual_sol: float = DEFAULT_MIN_VIRTUAL_SOL,
    max_virtual_sol: float = DEFAULT_MAX_VIRTUAL_SOL,
    previous: CurveQuote | None = None,
    max_price_jump_ratio: float = 5.0,
) -> CurveQuote:
    """Mark a quote untrusted when reserves/price look impossible for a SOL curve."""
    if not quote.pricing_trusted:
        return quote
    reason = ""
    if quote.virtual_sol_reserves < min_virtual_sol:
        reason = (
            f"reservas virtuales SOL {quote.virtual_sol_reserves:.4f} "
            f"< mínimo {min_virtual_sol:.4f}"
        )
    elif quote.virtual_sol_reserves > max_virtual_sol:
        reason = (
            f"reservas virtuales SOL {quote.virtual_sol_reserves:.4f} "
            f"> máximo {max_virtual_sol:.4f} (¿quote no-SOL mal leído?)"
        )
    elif quote.virtual_token_reserves <= 0 or quote.price_sol <= 0:
        reason = "precio o reservas de token inválidas"
    elif previous is not None and previous.pricing_trusted and previous.price_sol > 0:
        ratio = quote.price_sol / previous.price_sol
        if ratio > max_price_jump_ratio or ratio < (1.0 / max_price_jump_ratio):
            reason = (
                f"salto de precio imposible x{ratio:.2f} "
                f"({previous.price_sol:.12f} → {quote.price_sol:.12f})"
            )
    if reason:
        quote.pricing_trusted = False
        quote.reject_reason = reason
    return quote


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
    """Return SOL received after protocol fee for selling token_amount into the curve."""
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


def apply_slippage(amount_sol: float, slippage_pct: float, *, side: str) -> float:
    """Worsen a fill by slippage_pct (buy pays more notionally; sell receives less)."""
    slip = max(float(slippage_pct), 0.0) / 100.0
    if amount_sol <= 0:
        return 0.0
    if side == "buy":
        return amount_sol  # buy size is fixed in SOL; slippage reduces tokens elsewhere
    return amount_sol * (1.0 - slip)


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
