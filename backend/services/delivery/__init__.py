"""Delivery (plane 6): Inbox (notifications), Apprise email/Slack, signed webhooks. REST and MCP out live in the API
and ``operations.as_mcp``; nightly Parquet export in ``services.files.export_parquet``.

Channels per audience come from the pack's ``alert_rule`` config (``audiences.yaml`` → ``channels``). The Inbox copy is
written by the caller (the send step, inside its transaction); this module fans out to the external channels and never
raises for a channel failure: the failure is logged and returned per channel.

Transports are module-level functions (``_apprise_notify``, ``_http_post``) so tests replace them without network.
Webhook signature: ``X-Frontier-Signature: sha256=<hex HMAC-SHA256(secret, "<ts>." + body)>`` with
``X-Frontier-Timestamp: <ts>``; receivers verify with :func:`verify` (5 min tolerance).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

EXTERNAL = ("email", "slack", "webhook")


def deliver(*, channel: str, audience: str, title: str, body: str, data: dict[str, Any] | None = None) -> dict:
    from infra.notifications import notify

    out = {"inbox": notify(title, body, kind="alert", audience=audience, data=data or {}, source_kind="delivery")}
    if channel in ("email", "slack"):
        out[channel] = apprise_send(audience, title, body, channel=channel)
    elif channel == "webhook":
        out["webhook"] = webhook_send(audience, {"title": title, "body": body, "data": data or {}})
    return out


def fan_out(*, channels: list[str], audience: str, title: str, body: str, data: dict[str, Any] | None = None,
            replay: bool = False) -> dict[str, Any]:
    """External channels for one alert. Inbox is handled by the caller. Replays never leave the box."""
    out: dict[str, Any] = {}
    for ch in dict.fromkeys(channels or []):
        if ch == "inbox":
            continue
        if replay:
            out[ch] = "skipped_replay"
        elif ch in ("email", "slack"):
            out[ch] = "sent" if apprise_send(audience, title, body, channel=ch) else "not_configured_or_failed"
        elif ch == "webhook":
            out[ch] = "sent" if webhook_send(audience, {"title": title, "body": body, "data": data or {}}) \
                else "not_configured_or_failed"
        else:
            out[ch] = "unknown_channel"
    return out


def _urls(audience: str, channel: str | None) -> list[str]:
    from infra.workspace import workspace_id
    destination = _destination(audience)
    configured = destination.get(channel or "email") or []
    if (channel or "email") in destination or workspace_id() != "frontier":
        return configured
    raw = ""
    if channel:
        raw = os.getenv(f"APPRISE_URLS_{audience.upper()}_{channel.upper()}", "")
    raw = raw or os.getenv(f"APPRISE_URLS_{audience.upper()}", os.getenv("APPRISE_URLS", ""))
    return [u.strip() for u in raw.split(",") if u.strip()]


def _destination(audience: str) -> dict:
    from db.auth_models import Audience
    from db.base import SessionLocal
    from infra.connectors.secrets import decrypt_all
    with SessionLocal() as db:
        row = db.get(Audience, audience)
        return decrypt_all(row.delivery) if row else {}


def _apprise_notify(urls: list[str], title: str, body: str) -> bool:
    import apprise

    a = apprise.Apprise()
    for u in urls:
        a.add(u)
    return bool(a.notify(title=title, body=body))


def apprise_send(audience: str, title: str, body: str, *, channel: str | None = None) -> bool:
    urls = _urls(audience, channel)
    if not urls:
        return False
    try:
        return _apprise_notify(urls, title, body)
    except Exception as exc:  # noqa: BLE001
        logger.warning("apprise delivery failed: %s", exc)
        return False


def sign(secret: str, payload: bytes, ts: int) -> str:
    return "sha256=" + hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()


def verify(secret: str, payload: bytes, ts: int, signature: str, *, now: int | None = None,
           tolerance_s: int = 300) -> bool:
    if abs((now if now is not None else int(time.time())) - int(ts)) > tolerance_s:
        return False
    return hmac.compare_digest(sign(secret, payload, int(ts)), signature or "")


def _http_post(url: str, content: bytes, headers: dict[str, str]) -> int:
    import httpx

    return httpx.post(url, content=content, timeout=10, headers=headers).status_code


def webhook_send(audience: str, payload: dict[str, Any], *, ts: int | None = None) -> bool:
    from infra.workspace import workspace_id
    destination = _destination(audience)
    url, secret = destination.get("webhook_url"), destination.get("webhook_secret")
    if workspace_id() == "frontier" and "webhook_url" not in destination:
        url = os.getenv(f"WEBHOOK_URL_{audience.upper()}") or os.getenv("WEBHOOK_URL")
        secret = os.getenv(f"WEBHOOK_SECRET_{audience.upper()}") or os.getenv("WEBHOOK_SECRET", "")
    if not url or not secret:
        return False
    body = json.dumps(payload, default=str, sort_keys=True).encode()
    ts = ts or int(time.time())
    headers = {"Content-Type": "application/json", "X-Frontier-Timestamp": str(ts),
               "X-Frontier-Signature": sign(secret, body, ts), "X-Frontier-Audience": audience}
    try:
        return _http_post(url, body, headers) < 300
    except Exception as exc:  # noqa: BLE001
        logger.warning("webhook delivery failed: %s", exc)
        return False
