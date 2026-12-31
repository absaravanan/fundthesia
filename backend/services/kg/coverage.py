"""Coverage for configured Directory records and their sources."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.kg_models import Channel, Node
from db.platform_models import Connection, SourceItem

BLIND_SPOT = 0.70


def report(db: Session, *, days: int = 90, as_of: datetime | None = None) -> dict[str, Any]:
    as_of = as_of or datetime.now(timezone.utc)
    since = as_of - timedelta(days=days)
    rows = db.execute(
        select(Connection.connection_id, Connection.connector_type, Connection.meta, func.count(SourceItem.item_id),
               func.count(SourceItem.item_id).filter(func.jsonb_array_length(SourceItem.entities) > 0))
        .join(SourceItem, SourceItem.connection_id == Connection.connection_id, isouter=True)
        .where((SourceItem.first_seen_at.is_(None)) | (SourceItem.first_seen_at >= since))
        .group_by(Connection.connection_id, Connection.connector_type, Connection.meta)
    ).all()
    by_entity: dict[str, dict[str, Any]] = {}
    sources = []
    for cid, ctype, meta, n, attributed in rows:
        entity = (meta or {}).get("entity", "unattributed")
        sources.append({"connection_id": cid, "connector_type": ctype, "entity": entity, "items": n,
                        "attributed": attributed, "share": round(attributed / n, 3) if n else None})
        d = by_entity.setdefault(entity, {"entity": entity, "items": 0, "attributed": 0, "sources": 0})
        d["items"] += n
        d["attributed"] += attributed
        d["sources"] += 1
    for d in by_entity.values():
        d["share"] = round(d["attributed"] / d["items"], 3) if d["items"] else None
        d["blind_spot"] = d["share"] is not None and d["share"] < BLIND_SPOT
    from services.workspaces.entities import definitions
    from services.workspaces.entity_types import classification
    _, types = definitions(db)
    configured = {definition["id"] for definition in types}
    from services.config import store
    catalog = {row.body.get("id", row.key): row.body.get("type") for row in store.list_objects(db, kind="entity")}
    records = [node for node in db.scalars(select(Node).where(Node.redirect_to.is_(None), Node.created_at <= as_of))
               if classification(db, node, types, catalog=catalog) in configured]
    channels = dict(db.execute(select(Channel.node_id, func.count()).group_by(Channel.node_id)).all())
    for node in records:
        entity_id, name = node.id, node.name
        by_entity.setdefault(entity_id, {"entity": entity_id, "items": 0, "attributed": 0, "sources": 0, "share": None,
                                   "blind_spot": True})
        by_entity[entity_id]["name"] = name
        by_entity[entity_id]["channels"] = channels.get(entity_id, 0)
    return {"as_of": as_of.isoformat(), "days": days, "entities": sorted(by_entity.values(), key=lambda d: -d["items"]),
            "sources": sources}


def write_markdown(rep: dict[str, Any], path: Path) -> None:
    lines = [f"# Coverage report ({rep['days']} days to {rep['as_of'][:10]})", "",
             "Share of in-window items attributed to a registered entity. Below 70% marks a blind spot.", "",
             "| Subject | Channels | Sources | Items | Attributed | Share | Blind spot |", "|---|---|---|---|---|---|---|"]
    for d in rep["entities"]:
        share = f"{d['share']:.0%}" if d.get("share") is not None else "–"
        lines.append(f"| {d.get('name', d['entity'])} | {d.get('channels', 0)} | {d['sources']} | {d['items']} | "
                     f"{d['attributed']} | {share} | {'yes' if d.get('blind_spot') else ''} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
