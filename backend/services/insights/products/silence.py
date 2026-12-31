"""Silence signals (REVIEW_V4 I3): a registered person, lab or repo quiet for k× its own median gap; a repo archived;
a published post edited or deleted; a burst of job roles removed. Emits ``Insight(type=silence)`` drafts at low tier
(they rise only when they join another signal). Point-in-time: items with ``available_at <= as_of`` only."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.platform_models import Connection, SourceItem
from services.features import operators as op
from services.insights.products._common import emit_insight, put_evidence

ACTIVITY = ("post", "tweet", "paper", "repo", "release", "article", "model", "dataset", "video")
LOOKBACK_DAYS = 365
EVENT_WINDOW_DAYS = 7


def _repo(item: SourceItem) -> str | None:
    if item.kind != "repo" and item.std_kind != "Repo":
        return None
    name = (item.std or {}).get("full_name") or (item.meta or {}).get("repo") or (item.meta or {}).get("full_name")
    return f"repo:{name}" if name else None


def channel_silence(db: Session, as_of: datetime) -> list[dict[str, Any]]:
    """Connection-level: quiet for 3× a third of its watchdog window (an ops event as much as a signal)."""
    last, expected = {}, {}
    for (conn,) in db.execute(select(Connection).where(Connection.is_enabled.is_(True), Connection.category == "source")):
        if _coverage_ok(conn, as_of) and conn.last_item_at and conn.last_item_at <= as_of:
            last[conn.connection_id] = conn.last_item_at
            expected[conn.connection_id] = (conn.quiet_after_hours or 24 * 14) / 24 / 3
    return [{**r, "scope": "channel"} for r in op.silence(last, expected, as_of)]


def entity_silence(db: Session, as_of: datetime, *, k: float = 3.0, min_events: int = 5) -> list[dict[str, Any]]:
    stamps: dict[str, list[datetime]] = defaultdict(list)
    connections = {c.connection_id: c for c in db.execute(select(Connection)).scalars()}
    uncertain = set()
    for item in db.execute(select(SourceItem).where(
            SourceItem.kind.in_(ACTIVITY), SourceItem.available_at <= as_of,
            SourceItem.available_at > as_of - timedelta(days=LOOKBACK_DAYS))).scalars():
        if not _coverage_ok(connections.get(item.connection_id), as_of):
            uncertain.update(item.entities or [])
            if _repo(item):
                uncertain.add(_repo(item))
            continue
        for e in item.entities or []:
            stamps[e].append(item.available_at)
        repo = _repo(item)
        if repo:
            stamps[repo].append(item.available_at)
    out = []
    for key, ts in stamps.items():
        if key in uncertain:
            continue
        s = op.gap_silence(ts, as_of, k=k, min_events=min_events)
        if s:
            out.append({"key": key, "scope": "entity", "kind": "quiet", **s})
    return sorted(out, key=lambda r: -r["ratio"])


def events(db: Session, as_of: datetime, *, min_removed: int = 3) -> list[dict[str, Any]]:
    """Archived repos, edited / deleted posts and job-removal bursts in the last week."""
    lo = as_of - timedelta(days=EVENT_WINDOW_DAYS)
    out: list[dict[str, Any]] = []
    removed: dict[str, list[str]] = defaultdict(list)
    for item in db.execute(select(SourceItem).where(SourceItem.available_at > lo, SourceItem.available_at <= as_of,
                                                    SourceItem.kind.in_(("repo", "post", "tweet", "job_removed",
                                                                         "page_change")))).scalars():
        meta, std = item.meta or {}, item.std or {}
        ents = list(item.entities or [])
        if item.kind == "repo" and (meta.get("archived") or std.get("event") == "archived"
                                    or (meta.get("change") == "archived")):
            out.append({"key": _repo(item) or item.item_id, "scope": "entity", "kind": "repo_archived",
                        "entities": ents, "item_id": item.item_id, "at": item.available_at.isoformat()})
        elif item.kind in ("post", "tweet") and (meta.get("deleted") or meta.get("edited") or (item.version or 1) > 1):
            out.append({"key": item.item_id, "scope": "entity", "kind": "post_deleted" if meta.get("deleted")
                        else "post_edited", "entities": ents, "item_id": item.item_id,
                        "at": item.available_at.isoformat()})
        elif item.kind == "job_removed":
            for e in ents:
                removed[e].append(item.item_id)
    for lab, ids in removed.items():
        if len(ids) >= min_removed:
            out.append({"key": lab, "scope": "entity", "kind": "roles_removed", "entities": [lab], "count": len(ids),
                        "item_ids": ids[:20], "at": as_of.isoformat()})
    return out


def signals(db: Session, as_of: datetime) -> list[dict[str, Any]]:
    """Everything silent as of a date, channels first by ratio (the radar's ``silence`` list)."""
    return [*entity_silence(db, as_of), *events(db, as_of), *channel_silence(db, as_of)]


def run(db: Session, as_of: datetime) -> list[str]:
    """Daily job: one ``silence`` draft per entity signal per ISO week (idempotent)."""
    year, week, _ = as_of.isocalendar()
    created = []
    for s in [*entity_silence(db, as_of), *events(db, as_of)]:
        ents = s.get("entities") or ([s["key"]] if s.get("scope") == "entity" and s["kind"] in ("quiet", "roles_removed") else [])
        if s["kind"] == "quiet":
            claim = (f"{s['key']} has been quiet for {s['days_quiet']:g} days, {s['ratio']:g}× its median gap of "
                     f"{s['median_gap_days']:g} days ({s['events']} items in the last year).")
        elif s["kind"] == "roles_removed":
            claim = f"{s['key']} removed {s['count']} job postings in the last {EVENT_WINDOW_DAYS} days."
        else:
            claim = f"{s['kind'].replace('_', ' ').capitalize()}: {s['key']}."
        ev = put_evidence(db, producer="code:silence", available_at=as_of, value=s)
        ins, new = emit_insight(db, key=(s["key"], s["kind"], f"{year}W{week:02d}"), type="silence", claim=claim,
                                entities=ents, available_at=as_of, evidence_ids=[ev], status="draft", tier="low",
                                features={"subtype": s["kind"], "silence": s},
                                data_limitations=["absence of items can be a coverage gap, not a behaviour change"])
        if new:
            created.append(ins.id)
    return created


def _coverage_ok(connection, as_of: datetime) -> bool:
    if connection is None or not connection.is_enabled or connection.status != "healthy":
        return False
    cadence = float((connection.config or {}).get("cadence_hours") or 24)
    last = connection.last_success_at
    return bool(last and last <= as_of and as_of - last <= timedelta(hours=max(2 * cadence, 1))
                and connection.consecutive_failures == 0)
