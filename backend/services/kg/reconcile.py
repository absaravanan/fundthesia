"""The reconciler: the register is declarative; connections, schedules and push subscriptions are derived.

Runs on every changelog write that touches channels or status, and nightly. For each active channel of
an entity that is ``core`` or ``watch``, upsert a ``connections`` row (connector type + config + tags) and a
schedule; a retired entity disables its connections (history kept). Nobody edits connector config by hand.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Channel, Identity, Node
from db.platform_models import Connection, ConnectionStream, Schedule
from db.types import new_id, now
from infra.push import ensure_websub, websub_topics
from services.kg.register import current_status

DEFAULT_CADENCE = {
    "blog": "17 * * * *", "news": "*/30 * * * *", "cards": "23 */6 * * *", "pricing": "41 */6 * * *",
    "changelog": "11 */3 * * *", "jobs": "5 6 * * *", "x": "*/20 * * * *", "github": "7 */2 * * *",
    "hf": "13 */2 * * *", "edgar": "*/15 * * * *", "arxiv": "30 1 * * *", "site": "0 4 * * 1",
    "people": "0 5 * * *", "prices": "15 22 * * 1-5",
}
CATEGORY = {"postgres": "database", "sql": "database"}
# secrets come from the deployment environment, never from pack config
SECRET_ENV = {"x": {"bearer_token": "X_BEARER_TOKEN"}, "github": {"token": "GITHUB_TOKEN"},
              "huggingface": {"token": "HF_TOKEN"}, "scholar": {"api_key": "S2_API_KEY"},
              "prices": {"tiingo_api_key": "TIINGO_API_KEY"}}
SECRET_ENV_ALIASES = {"X_BEARER_TOKEN": ("TWITTER_BEARER_TOKEN",)}
REQUIRED_SECRETS = {"x": ("bearer_token",)}
ENV_DEFAULTS = {"edgar": {"user_agent": ("EDGAR_IDENTITY", "fundthesia/0.2 research crawler")}}


def resolve_config(connector_type: str, config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str], bool]:
    """Fill env-provided settings and secrets. Returns (config, encrypted secrets, runnable)."""
    import os

    from infra.connectors.secrets import encrypt_value

    cfg = dict(config)
    for field, (env, default) in ENV_DEFAULTS.get(connector_type, {}).items():
        cfg.setdefault(field, os.getenv(env, default))
    secrets = {}
    for field, env in SECRET_ENV.get(connector_type, {}).items():
        for name in (env, *SECRET_ENV_ALIASES.get(env, ())):
            value = os.getenv(name, "").strip()
            if value:
                secrets[field] = encrypt_value(value)
                break
    runnable = all(f in secrets for f in REQUIRED_SECRETS.get(connector_type, ()))
    return cfg, secrets, runnable


def _slug(ch: Channel) -> str:
    return f"{ch.node_id}-{ch.type}-{ch.connector_type}".replace(":", "-").replace("/", "-").lower()[:120]


def channel_for_connection(db: Session, connection: Connection) -> Channel | None:
    channel = db.scalar(select(Channel).where(Channel.connection_id == connection.connection_id))
    if channel is not None:
        return channel
    if (connection.meta or {}).get("managed_by") != "reconciler":
        return None
    # Imported registers may regenerate channel IDs while retaining the connection's stable slug.
    candidates = db.scalars(select(Channel).where(Channel.connector_type == connection.connector_type))
    matches = [c for c in candidates if _slug(c) == connection.slug]
    if len(matches) != 1:
        return None
    channel = matches[0]
    channel.connection_id = connection.connection_id
    connection.meta = {**(connection.meta or {}), "channel_id": channel.id, "entity": channel.node_id}
    return channel


def reconcile(db: Session, *, pack: str = "frontier", connector_type: str | None = None) -> dict[str, Any]:
    stats = {"created": 0, "updated": 0, "disabled": 0, "schedules": 0, "websub_subscribe": 0,
             "websub_unsubscribe": 0, "stream_filters": 0}
    query = select(Channel, Node).join(Node, Node.id == Channel.node_id).where(Node.pack == pack)
    if connector_type is not None:
        query = query.where(Channel.connector_type == connector_type)
    channels = db.execute(query).all()
    for ch, node in channels:
        status = current_status(db, node.id)
        cfg, secrets, runnable = resolve_config(ch.connector_type, ch.config or {})
        active = ch.status == "active" and status in ("core", "watch") and node.redirect_to is None and runnable
        slug = _slug(ch)
        conn = db.get(Connection, ch.connection_id) if ch.connection_id else None
        if conn is None:
            conn = db.execute(select(Connection).where(Connection.slug == slug)).scalar_one_or_none()
        tags = sorted({pack, node.id, node.kind, f"channel:{ch.type}", f"reliability:{ch.reliability}"})
        if conn is None:
            if not active:
                continue
            conn = Connection(connection_id=new_id("conn"), connector_type=ch.connector_type,
                              category=CATEGORY.get(ch.connector_type, "source"), name=f"{node.name} · {ch.type}",
                              slug=slug, config=cfg, secrets=secrets, is_enabled=True, tags=tags,
                              meta={"channel_id": ch.id, "entity": node.id, "managed_by": "reconciler"},
                              quiet_after_hours=_quiet_hours(ch.type))
            db.add(conn)
            stats["created"] += 1
        else:
            changed = conn.config != cfg or conn.is_enabled != active or sorted(conn.tags or []) != tags
            conn.config, conn.is_enabled, conn.tags = cfg, active, tags
            if secrets:
                conn.secrets = {**(conn.secrets or {}), **secrets}
            if changed:
                stats["updated" if active else "disabled"] += 1
        ch.connection_id = conn.connection_id
        conn.meta = {**(conn.meta or {}), "channel_id": ch.id, "entity": node.id, "managed_by": "reconciler"}
        db.flush()
        stats["schedules"] += _ensure_schedule(db, conn, ch, active)
        for topic, hub in websub_topics(ch.connector_type, cfg):
            act = ensure_websub(db, topic=topic, hub=hub, connection_id=conn.connection_id, active=active)
            if act != "none":
                stats[f"websub_{act}"] += 1
        stats["stream_filters"] += _derive_streams(db, conn, ch, node)
    db.flush()
    return stats


def _quiet_hours(ctype: str) -> int | None:
    return {"blog": 24 * 21, "x": 24 * 7, "github": 24 * 30, "jobs": 24 * 14, "edgar": None}.get(ctype)


def _ensure_schedule(db: Session, conn: Connection, ch: Channel, active: bool) -> int:
    sid = f"sched-{conn.connection_id}"
    row = db.get(Schedule, sid)
    cron = ch.cadence or DEFAULT_CADENCE.get(ch.type, "0 */6 * * *")
    if row is None:
        if not active:
            return 0
        from infra.scheduler.cron import next_fire

        row = Schedule(schedule_id=sid, name=f"sync {conn.name}", slug=sid, cron=cron, timezone="UTC",
                       target_kind="connector", target=conn.connection_id, target_args={}, catchup="once",
                       is_active=True, next_run_at=next_fire(cron, "UTC", now()),
                       meta={"managed_by": "reconciler", "channel_id": ch.id})
        db.add(row)
        return 1
    row.cron = cron
    row.is_active = active
    return 0


def _derive_streams(db: Session, conn: Connection, ch: Channel, node: Node) -> int:
    """Stream filters (``connection_streams``): a channel may name the streams to sync (``config.streams``);
    a bluesky connection gets its Jetstream DID filter (``metadata.wanted_dids``) from the entity's identities."""
    from infra.connectors.registry import get_connector_class

    try:
        spec = get_connector_class(conn.connector_type).spec
    except Exception:  # noqa: BLE001 - unknown type: nothing to derive
        return 0
    wanted = (ch.config or {}).get("streams")
    dids: list[str] = []
    if conn.connector_type == "bluesky":
        dids = sorted({i.numeric_id for i in db.execute(select(Identity).where(
            Identity.node_id == node.id, Identity.platform == "bluesky", Identity.superseded_at.is_(None))).scalars()
            if i.numeric_id and i.numeric_id.startswith("did:")})
    if wanted is None and not dids:
        return 0
    changed = 0
    for st in spec.streams:
        row = db.get(ConnectionStream, (conn.connection_id, st.name))
        enabled = True if wanted is None else st.name in wanted
        meta_add = {"wanted_dids": dids} if dids else {}
        if row is None:
            db.add(ConnectionStream(connection_id=conn.connection_id, stream=st.name, enabled=enabled,
                                    sync_mode=st.sync_mode, cursor_field=st.cursor_field,
                                    metadata_={"managed_by": "reconciler", **meta_add}))
            changed += 1
        else:
            new_meta = {**(row.metadata_ or {}), **meta_add}
            if row.enabled != enabled or new_meta != (row.metadata_ or {}):
                row.enabled, row.metadata_ = enabled, new_meta
                changed += 1
    db.flush()
    return changed


def nightly(pack: str = "frontier") -> dict[str, Any]:
    """Nightly reconcile (also runs on every register_changed outbox event)."""
    from db.base import SessionLocal

    with SessionLocal() as db:
        out = reconcile(db, pack=pack)
        db.commit()
    return out
