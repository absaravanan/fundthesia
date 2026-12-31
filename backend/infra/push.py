"""Push receivers: a hint, not the source of truth (ARCHITECTURE §4.1a).

* WebSub (blogs, YouTube): verify the subscription challenge; check ``X-Hub-Signature(-256)`` HMAC.
* Hugging Face webhooks: check ``X-Webhook-Secret``.
* Bluesky Jetstream: a websocket consumer filtered to registered DIDs.

Every delivery is deduped on its delivery id, answered with 202 within a second, and turned into a
connector sync job for the affected connection. A slower reconciliation poll still runs.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.data_models import PushDelivery, WebSubSubscription
from db.types import new_id, now

logger = logging.getLogger(__name__)


class SignatureError(ValueError):
    pass


def verify_hub_signature(secret: str, body: bytes, header: str | None) -> None:
    """``X-Hub-Signature-256: sha256=<hex>`` (or legacy ``sha1=``)."""
    if not header or "=" not in header:
        raise SignatureError("missing signature")
    algo, _, sig = header.partition("=")
    digestmod = {"sha256": hashlib.sha256, "sha1": hashlib.sha1}.get(algo.lower())
    if digestmod is None:
        raise SignatureError(f"unsupported algorithm {algo}")
    expected = hmac.new(secret.encode(), body, digestmod).hexdigest()
    if not hmac.compare_digest(expected, sig.strip()):
        raise SignatureError("bad signature")


def verify_shared_secret(expected: str, header: str | None) -> None:
    if not header or not hmac.compare_digest(expected, header):
        raise SignatureError("bad webhook secret")


def record(db: Session, *, channel: str, delivery_id: str, topic: str | None, connection_id: str | None,
           payload: dict[str, Any]) -> bool:
    """Insert once; returns False for a duplicate delivery."""
    res = db.execute(insert(PushDelivery).values(
        id=new_id("push"), channel=channel, delivery_id=delivery_id, topic=topic, connection_id=connection_id,
        payload=payload, received_at=now()).on_conflict_do_nothing(constraint="uq_push_delivery")
        .returning(PushDelivery.id))
    return res.scalar() is not None


def delivery_id_for(body: bytes, header_id: str | None) -> str:
    return header_id or hashlib.sha256(body).hexdigest()[:32]


def websub_subscription(db: Session, topic: str) -> WebSubSubscription | None:
    return db.get(WebSubSubscription, topic)


async def enqueue_sync(connection_id: str | None) -> str | None:
    if not connection_id:
        return None
    from infra.connectors.tasks import sync_connection_job
    from infra.jobs.runtime import defer

    await defer(sync_connection_job, connection_id=connection_id, trigger="push",
                queueing_lock=f"push-sync:{connection_id}")
    return connection_id


async def jetstream_consume(dids: set[str], *, url: str = "wss://jetstream2.us-east.bsky.network/subscribe",
                            on_event=None, max_events: int | None = None) -> int:  # pragma: no cover - network
    """Long-running consumer (worker process `bg`): filtered to registered DIDs."""
    import websockets  # type: ignore

    params = "&".join(f"wantedDids={d}" for d in sorted(dids)) + "&wantedCollections=app.bsky.feed.post"
    n = 0
    async with websockets.connect(f"{url}?{params}") as ws:
        async for msg in ws:
            evt = json.loads(msg)
            n += 1
            if on_event:
                await on_event(evt)
            if max_events and n >= max_events:
                break
    return n


# ---------------------------------------------------------------------------
# WebSub subscriptions (derived by the reconciler; subscribed and renewed by jobs)
# ---------------------------------------------------------------------------

YOUTUBE_HUB = "https://pubsubhubbub.appspot.com/subscribe"
YOUTUBE_TOPIC = "https://www.youtube.com/xml/feeds/videos.xml?channel_id={cid}"
DEFAULT_LEASE_S = 10 * 24 * 3600


def callback_url(topic: str, *, workspace_id: str | None = None, secret: str | None = None) -> str:
    import os
    from urllib.parse import quote

    base = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    from infra.workspace import current_scope
    wid = workspace_id or current_scope().workspace_id
    token = f"&verification={verification_token(secret, topic)}" if secret else ""
    return f"{base}/api/workspaces/{quote(wid, safe='')}/system/push/websub?topic={quote(topic, safe='')}{token}"


def verification_token(secret: str, topic: str) -> str:
    return hmac.new(secret.encode(), f"websub-verification:{topic}".encode(), hashlib.sha256).hexdigest()


def websub_topics(connector_type: str, config: dict[str, Any]) -> list[tuple[str, str]]:
    """(topic, hub) pairs a connection can be pushed on: YouTube channels always (Google's hub); RSS
    feeds only when the channel config names the hub the feed advertises (``websub_hub``/``websub_hubs``)."""
    out: list[tuple[str, str]] = []
    if connector_type == "youtube":
        out += [(YOUTUBE_TOPIC.format(cid=c), YOUTUBE_HUB) for c in config.get("channel_ids") or []]
    elif connector_type == "rss":
        hubs = dict(config.get("websub_hubs") or {})
        default = config.get("websub_hub")
        for feed in config.get("feeds") or []:
            hub = hubs.get(feed) or default
            if hub:
                out.append((feed, hub))
    return out


def ensure_websub(db: Session, *, topic: str, hub: str, connection_id: str, active: bool) -> str:
    """Upsert the subscription row. Returns the action the subscribe job must take (or ``none``)."""
    import secrets as _secrets

    row = db.get(WebSubSubscription, topic)
    if row is None:
        if not active:
            return "none"
        db.add(WebSubSubscription(topic=topic, hub=hub, connection_id=connection_id,
                                  secret=_secrets.token_hex(24), status="pending"))
        db.flush()
        return "subscribe"
    row.hub, row.connection_id = hub, connection_id
    if active and row.status in ("unsubscribed", "unsubscribe", "failed"):
        row.status = "pending"
        return "subscribe"
    if not active and row.status in ("active", "pending"):
        row.status = "unsubscribe"
        return "unsubscribe"
    return "none"


async def hub_request(row: WebSubSubscription, mode: str, *, transport: Any = None,
                      lease_seconds: int = DEFAULT_LEASE_S) -> bool:
    import httpx

    data = {"hub.mode": mode, "hub.topic": row.topic, "hub.callback": callback_url(row.topic, workspace_id=row.workspace_id, secret=row.secret),
            "hub.verify": "async", "hub.secret": row.secret, "hub.lease_seconds": str(lease_seconds)}
    async with httpx.AsyncClient(timeout=20, transport=transport) as client:
        r = await client.post(row.hub, data=data)
    return r.status_code in (202, 204)


async def sync_websub(*, transport: Any = None, renew_within_hours: int = 48) -> dict[str, int]:
    """Job: (re)subscribe pending rows, unsubscribe retired ones, renew leases that expire soon."""
    from datetime import timedelta

    from sqlalchemy import or_, select

    from db.base import SessionLocal

    stats = {"subscribed": 0, "unsubscribed": 0, "renewed": 0, "failed": 0}
    with SessionLocal() as db:
        soon = now() + timedelta(hours=renew_within_hours)
        rows = db.execute(select(WebSubSubscription).where(or_(
            WebSubSubscription.status.in_(("pending", "unsubscribe")),
            (WebSubSubscription.status == "active") & or_(WebSubSubscription.lease_expires_at.is_(None),
                                                          WebSubSubscription.lease_expires_at < soon)))).scalars().all()
        for row in rows:
            mode = "unsubscribe" if row.status == "unsubscribe" else "subscribe"
            renew = row.status == "active"
            try:
                ok = await hub_request(row, mode, transport=transport)
            except Exception as exc:  # noqa: BLE001
                logger.warning("websub %s %s failed: %s", mode, row.topic, exc)
                ok = False
            if not ok:
                stats["failed"] += 1
                if not renew:
                    row.status = "failed"
                continue
            if mode == "unsubscribe":
                row.status = "unsubscribed"
                stats["unsubscribed"] += 1
            else:
                # the hub verifies asynchronously (GET → status active); the lease is what we asked for
                row.lease_expires_at = now() + timedelta(seconds=DEFAULT_LEASE_S)
                stats["renewed" if renew else "subscribed"] += 1
        db.commit()
    return stats


# ---------------------------------------------------------------------------
# Bluesky Jetstream (long-running consumer; offline-testable with a fake stream)
# ---------------------------------------------------------------------------


def jetstream_filter(db: Session) -> dict[str, str]:
    """DID → connection id, from the ``wanted_dids`` the reconciler writes on bluesky ``connection_streams``."""
    from sqlalchemy import select

    from db.platform_models import Connection, ConnectionStream

    out: dict[str, str] = {}
    rows = db.execute(select(ConnectionStream, Connection).join(
        Connection, Connection.connection_id == ConnectionStream.connection_id).where(
        Connection.connector_type == "bluesky", Connection.is_enabled.is_(True))).all()
    for cs, conn in rows:
        for did in (cs.metadata_ or {}).get("wanted_dids") or []:
            out.setdefault(did, conn.connection_id)
    return out


async def handle_jetstream_event(evt: dict[str, Any], dids: dict[str, str], *, enqueue=None) -> str | None:
    """Record one Jetstream event (deduped on did+rev/time) and enqueue a sync of the owning connection."""
    from db.base import SessionLocal

    did = evt.get("did")
    conn_id = dids.get(did or "")
    if conn_id is None:
        return None
    commit = evt.get("commit") or {}
    delivery = f"{did}:{commit.get('rev') or evt.get('time_us')}"
    with SessionLocal() as db:
        fresh = record(db, channel="jetstream", delivery_id=delivery, topic=commit.get("collection"),
                       connection_id=conn_id, payload={"did": did, "kind": evt.get("kind"),
                                                       "rkey": commit.get("rkey"), "time_us": evt.get("time_us")})
        db.commit()
    if not fresh:
        return None
    await (enqueue or enqueue_sync)(conn_id)
    return conn_id


async def jetstream_worker(*, stream_factory=None, max_events: int | None = None, enqueue=None,
                           refresh_every: int = 500) -> dict[str, int]:
    """Long-running task (queue ``bg``): consume Jetstream filtered to registered DIDs.

    ``stream_factory(dids, cursor) -> async iterator of event dicts`` (default: the websocket); tests pass a
    fake. The DID filter is re-read from the reconciler's output every ``refresh_every`` events, and the
    consumer reconnects from the last ``time_us`` cursor.
    """
    from db.base import SessionLocal

    stats = {"events": 0, "enqueued": 0, "reconnects": 0}
    cursor: int | None = None
    while True:
        with SessionLocal() as db:
            dids = jetstream_filter(db)
        if not dids:
            return stats
        factory = stream_factory or _websocket_stream
        seen_in_conn = 0
        async for evt in factory(set(dids), cursor):
            stats["events"] += 1
            seen_in_conn += 1
            cursor = evt.get("time_us") or cursor
            if await handle_jetstream_event(evt, dids, enqueue=enqueue):
                stats["enqueued"] += 1
            if max_events and stats["events"] >= max_events:
                return stats
            if seen_in_conn >= refresh_every:
                break  # reconnect with a refreshed DID filter
        else:
            if stream_factory is not None:
                return stats  # a finite fake stream ended
        stats["reconnects"] += 1


async def _websocket_stream(dids: set[str], cursor: int | None):  # pragma: no cover - network
    import websockets  # type: ignore

    url = "wss://jetstream2.us-east.bsky.network/subscribe"
    params = "&".join(f"wantedDids={d}" for d in sorted(dids)) + "&wantedCollections=app.bsky.feed.post"
    if cursor:
        params += f"&cursor={cursor}"
    async with websockets.connect(f"{url}?{params}") as ws:
        async for msg in ws:
            yield json.loads(msg)
