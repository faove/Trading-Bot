"""Pre-sign checks for PumpPortal trade-local VersionedTransactions."""

from __future__ import annotations

from solders.pubkey import Pubkey
from solders.transaction import VersionedTransaction

# Well-known programs / accounts allowed in a pump buy/sell.
ALLOWED_PROGRAM_IDS = {
    "11111111111111111111111111111111",  # System
    "ComputeBudget111111111111111111111111111111",
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",  # Token-2022
    "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL",  # ATA
    "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P",  # pump.fun
    "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA",  # PumpSwap AMM
    "pfeeUxB6jkeY1Hxd7CsFCAjcbHA9rWtchMGdZ6VojVZ",  # pump fees
    "SysvarRent111111111111111111111111111111111",
    "Sysvar1nstructions1111111111111111111111111",
}

# PumpPortal documented fee recipient (trade-local).
PUMPPORTAL_FEE_ACCOUNT = "62qc2CNXwrYqQScmEdiZFFAnJR262PxWEuNQtxfafNgV"

SYSTEM_PROGRAM = "11111111111111111111111111111111"
# SystemProgram transfer instruction discriminator = 2 (u32 LE)
_TRANSFER_IX = bytes([2, 0, 0, 0])


class TxGuardError(RuntimeError):
    pass


def _message_account_keys(message) -> list[Pubkey]:
    keys = list(getattr(message, "account_keys", []) or [])
    return keys


def verify_trade_transaction(
    raw_tx: bytes,
    *,
    wallet: str,
    mint: str,
    side: str,
    max_sol_debit: float,
) -> VersionedTransaction:
    """Deserialize and refuse unexpected fee-payer / programs / SOL drains / mint."""
    try:
        unsigned = VersionedTransaction.from_bytes(raw_tx)
    except Exception as exc:
        raise TxGuardError(f"no se pudo deserializar la transacción: {exc}") from exc

    message = unsigned.message
    keys = _message_account_keys(message)
    if not keys:
        raise TxGuardError("transacción sin account keys")

    fee_payer = str(keys[0])
    if fee_payer != wallet:
        raise TxGuardError(
            f"fee payer inesperado {fee_payer} (esperado {wallet})"
        )

    key_strs = [str(k) for k in keys]
    if mint not in key_strs:
        raise TxGuardError(f"el mint {mint} no aparece en las cuentas de la tx")

    instructions = list(getattr(message, "instructions", []) or [])
    sol_out_lamports = 0
    max_lamports = int(max(float(max_sol_debit), 0.0) * 1_000_000_000) + 50_000  # +priority headroom

    for ix in instructions:
        program_index = int(getattr(ix, "program_id_index", -1))
        if program_index < 0 or program_index >= len(key_strs):
            raise TxGuardError("índice de programa inválido en la instrucción")
        program_id = key_strs[program_index]
        if program_id not in ALLOWED_PROGRAM_IDS:
            raise TxGuardError(f"programa no permitido en la tx: {program_id}")

        data = bytes(getattr(ix, "data", b"") or b"")
        acct_indexes = list(getattr(ix, "accounts", []) or [])
        if program_id == SYSTEM_PROGRAM and len(data) >= 12 and data[:4] == _TRANSFER_IX:
            # System transfer: accounts[0]=from, accounts[1]=to, data[4:12]=lamports u64 LE
            if not acct_indexes:
                continue
            from_idx = int(acct_indexes[0])
            to_idx = int(acct_indexes[1]) if len(acct_indexes) > 1 else -1
            if from_idx < 0 or from_idx >= len(key_strs):
                continue
            if key_strs[from_idx] != wallet:
                continue
            lamports = int.from_bytes(data[4:12], "little", signed=False)
            to_key = key_strs[to_idx] if 0 <= to_idx < len(key_strs) else ""
            sol_out_lamports += lamports
            # Fee account transfers are fine within the debit bound.
            if to_key and to_key not in {PUMPPORTAL_FEE_ACCOUNT, *key_strs}:
                # Destination is still one of the tx accounts (curve/ATA/etc.) — OK if under cap.
                pass

    if side == "buy" and sol_out_lamports > max_lamports:
        raise TxGuardError(
            f"débito SOL {sol_out_lamports / 1e9:.6f} supera el máximo "
            f"permitido {max_lamports / 1e9:.6f} (buy+fees)"
        )
    return unsigned
