"""Minimal async Solana JSON-RPC client."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import aiohttp


class RpcError(Exception):
    pass


class ConfirmationTimeoutError(RpcError):
    """Transaction was not confirmed before the deadline."""


class TransactionFailedError(RpcError):
    """Transaction landed but failed on-chain."""


class SolanaRpc:
    def __init__(self, rpc_url: str, session: aiohttp.ClientSession | None = None) -> None:
        self.rpc_url = rpc_url
        self._session = session
        self._owns_session = session is None

    async def __aenter__(self) -> "SolanaRpc":
        if self._session is None:
            self._session = aiohttp.ClientSession()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    async def call(self, method: str, params: list[Any] | None = None) -> Any:
        if self._session is None:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}
        timeout = aiohttp.ClientTimeout(total=20)
        async with self._session.post(self.rpc_url, json=payload, timeout=timeout) as response:
            response.raise_for_status()
            data = await response.json()
        if "error" in data:
            raise RpcError(str(data["error"]))
        return data.get("result")

    async def get_account_base64(self, pubkey: str) -> bytes | None:
        result = await self.call(
            "getAccountInfo",
            [pubkey, {"encoding": "base64", "commitment": "confirmed"}],
        )
        value = (result or {}).get("value")
        if not value:
            return None
        data = value.get("data")
        if isinstance(data, list) and data:
            import base64

            return base64.b64decode(data[0])
        return None

    async def send_raw_transaction(self, raw_tx: bytes, skip_preflight: bool = True) -> str:
        import base64

        encoded = base64.b64encode(raw_tx).decode("ascii")
        result = await self.call(
            "sendTransaction",
            [
                encoded,
                {
                    "encoding": "base64",
                    "skipPreflight": skip_preflight,
                    "preflightCommitment": "confirmed",
                    "maxRetries": 3,
                },
            ],
        )
        if not result:
            raise RpcError("empty sendTransaction result")
        return str(result)

    async def get_signature_status(self, signature: str) -> dict[str, Any] | None:
        result = await self.call(
            "getSignatureStatuses",
            [[signature], {"searchTransactionHistory": True}],
        )
        values = (result or {}).get("value") or []
        if not values:
            return None
        status = values[0]
        return dict(status) if isinstance(status, dict) else None

    async def confirm_transaction(
        self,
        signature: str,
        *,
        commitment: str = "confirmed",
        timeout_seconds: float = 60.0,
        poll_interval_seconds: float = 1.5,
    ) -> dict[str, Any]:
        """Wait until the signature reaches commitment or raise."""
        wanted = commitment if commitment in {"processed", "confirmed", "finalized"} else "confirmed"
        rank = {"processed": 1, "confirmed": 2, "finalized": 3}
        need = rank[wanted]
        deadline = time.monotonic() + max(float(timeout_seconds), 1.0)
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            status = await self.get_signature_status(signature)
            if status is not None:
                last = status
                err = status.get("err")
                if err is not None:
                    raise TransactionFailedError(
                        f"transaction {signature} failed on-chain: {err}"
                    )
                conf = str(status.get("confirmationStatus") or "")
                if conf in rank and rank[conf] >= need:
                    return status
                # Older nodes may only expose confirmations / slot once landed.
                if status.get("confirmations") is not None or status.get("slot") is not None:
                    if wanted != "finalized":
                        return status
            await asyncio.sleep(max(float(poll_interval_seconds), 0.2))
        raise ConfirmationTimeoutError(
            f"transaction {signature} not {wanted} within {timeout_seconds:.0f}s"
            + (f" (last={last})" if last else "")
        )

    async def get_transaction(
        self,
        signature: str,
        *,
        commitment: str = "confirmed",
    ) -> dict[str, Any] | None:
        result = await self.call(
            "getTransaction",
            [
                signature,
                {
                    "encoding": "jsonParsed",
                    "commitment": commitment,
                    "maxSupportedTransactionVersion": 0,
                },
            ],
        )
        return dict(result) if isinstance(result, dict) else None

    async def get_token_balance_ui(self, owner: str, mint: str) -> float | None:
        """Return UI token amount for owner+mint, or None if no account."""
        result = await self.call(
            "getTokenAccountsByOwner",
            [
                owner,
                {"mint": mint},
                {"encoding": "jsonParsed", "commitment": "confirmed"},
            ],
        )
        values = (result or {}).get("value") or []
        total = 0.0
        found = False
        for entry in values:
            try:
                info = (
                    ((entry.get("account") or {}).get("data") or {}).get("parsed") or {}
                ).get("info") or {}
                token_amount = info.get("tokenAmount") or {}
                ui = token_amount.get("uiAmount")
                if ui is None:
                    ui = float(token_amount.get("uiAmountString") or 0.0)
                total += float(ui or 0.0)
                found = True
            except (TypeError, ValueError, AttributeError):
                continue
        if not found:
            return None
        return total
