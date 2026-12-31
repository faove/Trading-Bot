"""Minimal async Solana JSON-RPC client."""

from __future__ import annotations

from typing import Any

import aiohttp


class RpcError(Exception):
    pass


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
