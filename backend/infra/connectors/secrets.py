"""Encryption for connection secrets (API keys, tokens, DB passwords, MCP headers).

Secrets are write-only through the API: they are encrypted with Fernet and
never returned, only reported as ``{"set": true}``. The key comes from
``CONNECTOR_SECRETS_KEY`` (a Fernet key) or is derived from ``JWT_SECRET_KEY``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

MASK = "••••••••"


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = os.getenv("CONNECTOR_SECRETS_KEY")
    if key:
        return Fernet(key.encode())
    try:
        from settings import JWT_SECRET_KEY as seed
    except Exception:  # pragma: no cover - settings missing in some tests
        seed = os.getenv("JWT_SECRET_KEY", "frontier-intel-dev-secret")
    derived = base64.urlsafe_b64encode(hashlib.sha256(f"connectors:{seed}".encode()).digest())
    return Fernet(derived)


def encrypt_value(value: Any) -> str:
    return _fernet().encrypt(json.dumps(value).encode()).decode()


def decrypt_value(token: str) -> Any:
    try:
        return json.loads(_fernet().decrypt(token.encode()).decode())
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Cannot decrypt connection secret (key changed?)") from exc


def split_config(config: dict[str, Any], secret_fields: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Split submitted config into (plain config, plaintext secrets)."""
    plain, secrets = {}, {}
    for key, value in (config or {}).items():
        if key in secret_fields:
            secrets[key] = value
        else:
            plain[key] = value
    return plain, secrets


def merge_encrypted(
    existing: dict[str, str] | None, updates: dict[str, Any]
) -> dict[str, str]:
    """Apply secret updates. ``MASK``/missing keeps the old value; ``""``/None clears it."""
    out = dict(existing or {})
    for key, value in updates.items():
        if value == MASK:
            continue
        if value in (None, ""):
            out.pop(key, None)
        else:
            out[key] = encrypt_value(value)
    return out


def decrypt_all(encrypted: dict[str, str] | None) -> dict[str, Any]:
    return {k: decrypt_value(v) for k, v in (encrypted or {}).items()}


def describe(encrypted: dict[str, str] | None, secret_fields: list[str]) -> dict[str, dict[str, bool]]:
    return {f: {"set": f in (encrypted or {})} for f in secret_fields}
