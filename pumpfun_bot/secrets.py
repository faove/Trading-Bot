"""Load the wallet key from the environment. Never log or return it for display."""

from __future__ import annotations

import json
import os
from typing import Optional

import base58
from solders.keypair import Keypair


class SecretError(Exception):
    """Raised when a required secret is missing or malformed."""


def load_private_key_material() -> Optional[str]:
    raw = os.environ.get("SOLANA_PRIVATE_KEY", "")
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def keypair_from_material(material: str) -> Keypair:
    text = material.strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SecretError("invalid json key") from exc
        if not isinstance(parsed, list) or not parsed:
            raise SecretError("invalid json key")
        try:
            secret = bytes(int(item) for item in parsed)
        except (TypeError, ValueError) as exc:
            raise SecretError("invalid json key") from exc
        return _keypair_from_secret_bytes(secret)

    try:
        decoded = base58.b58decode(text)
    except Exception as exc:
        raise SecretError("invalid base58 key") from exc
    return _keypair_from_secret_bytes(decoded)


def _keypair_from_secret_bytes(secret: bytes) -> Keypair:
    if len(secret) == 64:
        return Keypair.from_bytes(secret)
    if len(secret) == 32:
        return Keypair.from_seed(secret)
    raise SecretError("unexpected key length")


def load_trading_keypair() -> Keypair:
    material = load_private_key_material()
    if not material:
        raise SecretError("missing key")
    return keypair_from_material(material)


def redact_secrets(text: str) -> str:
    material = load_private_key_material()
    if not material:
        return text
    redacted = text.replace(material, "[CLAVE_OCULTA]")
    return redacted
