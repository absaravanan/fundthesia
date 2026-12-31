"""``lineage(ev)``: walk evidence inputs back to items and raw items (and blobs)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from db.data_models import Evidence
from db.platform_models import RawItem
from services.evidence.snapshots import for_evidence


def lineage(db: Session, eid: str, *, max_depth: int = 20, as_of: datetime | None = None, strict_replay: bool = False) -> dict[str, Any]:
    seen: set[str] = set()

    def walk(i: str, depth: int) -> dict[str, Any]:
        ev = db.get(Evidence, i)
        if ev is None:
            return {"id": i, "missing": True}
        if as_of and ((ev.available_at and ev.available_at > as_of) or (strict_replay and ev.available_at is None)):
            return {"id": i, "unavailable": True}
        node: dict[str, Any] = {"id": ev.id, "kind": ev.kind, "producer": ev.producer, "inputs": []}
        if ev.source_item_id:
            item = for_evidence(db, ev, as_of)
            if item is not None:
                node["item"] = {"item_id": item.item_id, "url": item.url, "title": item.title,
                                "connection_id": item.connection_id, "raw_id": item.raw_id}
                raw_id = (ev.meta or {}).get("raw_id") or item.raw_id
                raw = db.get(RawItem, raw_id) if raw_id else None
                if raw is not None and (as_of is None or raw.fetched_at <= as_of):
                    node["raw"] = {"raw_id": raw.raw_id, "content_hash": raw.content_hash, "blob_key": raw.blob_key,
                                   "fetched_at": raw.fetched_at.isoformat()}
        if i in seen or depth >= max_depth:
            node["truncated"] = True
            return node
        seen.add(i)
        node["inputs"] = [walk(p, depth + 1) for p in (ev.inputs or [])]
        return node

    return walk(eid, 0)


def roots(tree: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten to the raw items at the bottom of the tree."""
    out = []
    if tree.get("raw"):
        out.append(tree["raw"])
    for c in tree.get("inputs", []):
        out.extend(roots(c))
    return out
