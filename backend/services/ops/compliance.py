"""Compliance (ARCHITECTURE §8b, docs/compliance.md): ``purge <person>`` with a hashed tombstone, retention, audit.

The tombstone keeps only salted SHA-256 hashes of the purged node id, its normalised name and each
``platform:handle``. ``is_tombstoned`` is the public check the register loader and identity linking must call before
(re-)creating a person, so an erased person is not re-ingested from a seed file or a connector.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select

from db.base import SessionLocal
from db.eval_models import Tombstone
from db.kg_models import Claim, Identity, Node
from db.platform_models import Notification, RawItem
from services import audit

SALT = os.getenv("TOMBSTONE_SALT") or "frontier-intel-tombstone-v1"
RAW_RETENTION_DAYS = int(os.getenv("RAW_RETENTION_DAYS", "365"))  # raw person data: 12 months (§8b)
NOTIFICATION_RETENTION_DAYS = int(os.getenv("NOTIFICATION_RETENTION_DAYS", "180"))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def tomb_hash(kind: str, value: str) -> str:
    return hashlib.sha256(f"{SALT}|{kind}|{_norm(value)}".encode()).hexdigest()


def is_tombstoned(db, *, node_id: str | None = None, name: str | None = None,
                  handles: Iterable[tuple[str, str]] = ()) -> bool:
    """True when any of the id, the name or a (platform, handle) belongs to a purged person."""
    keys = []
    if node_id:
        keys.append(tomb_hash("node", node_id))
    if name:
        keys.append(tomb_hash("name", name))
    keys += [tomb_hash("handle", f"{p}:{h}") for p, h in handles]
    if not keys:
        return False
    return db.execute(select(Tombstone.hash).where(Tombstone.hash.in_(keys)).limit(1)).first() is not None


def purge_person(person_id: str, *, actor: str, reason: str = "GDPR erasure request") -> dict:
    from services.kg.register import log

    with SessionLocal() as db:
        n = db.get(Node, person_id)
        if n is None or n.kind != "person":
            raise KeyError(person_id)
        group = tomb_hash("node", person_id)
        hashes = {group: "node", tomb_hash("name", n.name): "name"}
        for alias in (n.attrs or {}).get("aliases") or []:
            hashes[tomb_hash("name", str(alias))] = "name"
        for i in db.execute(select(Identity).where(Identity.node_id == person_id)).scalars():
            hashes[tomb_hash("handle", f"{i.platform}:{i.handle}")] = "handle"
        for h, kind in hashes.items():
            if db.get(Tombstone, h) is None:
                db.add(Tombstone(hash=h, kind=kind, purged_id=group, reason=reason))
        n.name, n.attrs = "[purged]", {"tombstone": True, "purged_at": datetime.now(timezone.utc).isoformat()}
        ids = db.execute(delete(Identity).where(Identity.node_id == person_id)).rowcount
        cl = db.execute(delete(Claim).where(Claim.entity_id == person_id)).rowcount
        log(db, action="purge", args={"id": person_id}, actor=actor, rationale=reason)
        audit.record(db, actor=actor, action="compliance.purge", target=group, detail={"reason": reason,
                                                                                         "tombstones": len(hashes)})
        db.commit()
    return {"purged": person_id, "identities": ids, "claims": cl, "tombstones": len(hashes)}


def apply_retention(days: int | None = None, *, now: datetime | None = None) -> dict[str, Any]:
    """Weekly retention: raw payloads older than 12 months (person data lives there), old notifications."""
    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        from db.workspace_models import Workspace
        from infra.workspace import workspace_id
        from services.workspaces import active_config
        workspace = db.get(Workspace, workspace_id())
        configured = active_config(db, workspace).body.get("operations", {}).get("retention_days")
        days = days if days is not None else configured if configured is not None else RAW_RETENTION_DAYS
        if days < 1:
            raise ValueError("retention days must be positive")
        raw = db.execute(delete(RawItem).where(RawItem.fetched_at < now - timedelta(days=days))).rowcount or 0
        notes = db.execute(delete(Notification).where(
            Notification.created_at < now - timedelta(days=NOTIFICATION_RETENTION_DAYS))).rowcount or 0
        audit.record(db, actor="system", action="compliance.retention", target="raw_items",
                     detail={"raw_items": raw, "notifications": notes, "days": days})
        db.commit()
    return {"raw_items": raw, "notifications": notes, "days": days}
