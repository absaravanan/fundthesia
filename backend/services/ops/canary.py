"""Canary item (REVIEW_V4 R6): a synthetic, clearly marked item injected daily that must travel through every step
(normalise → prefilter → triage → extract → verify → revise). A scheduled check a few hours after the inject walks
the unit ledger; if the canary stopped anywhere, ops is alerted with the first step it did not reach (the pipeline
is silently broken even if every job says succeeded)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import Extraction, Insight, StoryItem
from db.platform_models import Connection, SourceItem
from db.workflow_models import ItemStage

CANARY_CONN = "conn-canary"
STEPS = ("normalise", "prefilter", "triage", "extract", "verify", "revise")


def inject(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        if db.get(Connection, CANARY_CONN) is None:
            db.add(Connection(connection_id=CANARY_CONN, connector_type="rss", category="source", name="canary",
                              slug=CANARY_CONN, config={}, secrets={}, is_enabled=False, tags=["frontier", "canary"],
                              meta={"entity": "lab:anthropic", "canary": True}))
            db.flush()
        iid = f"canary-{now.date().isoformat()}-{uuid.uuid4().hex[:6]}"
        db.add(SourceItem(item_id=iid, connection_id=CANARY_CONN, connector_type="rss", stream="canary",
                          external_id=iid, kind="article", url=f"https://canary.frontier-intel.local/{iid}",
                          title="[CANARY] Anthropic compute agreement test item",
                          text="[CANARY] This synthetic item checks that Anthropic compute deal news travels through every "
                               "pipeline step. It is never alerted.", content_hash=iid, first_seen_at=now,
                          available_at=now, published_at=now, meta={"canary": True}))
        db.commit()
    return iid


def _status(st: ItemStage) -> str:
    return "done" if st.status == "done" else f"{st.status}:{st.drop_reason or ''}"


def trace(db, item_id: str) -> dict[str, Any]:
    """Where the canary got to: one status per step (``done`` / ``<status>:<reason>`` / ``missing``)."""
    path: dict[str, str] = {s: "missing" for s in STEPS}
    for st in db.execute(select(ItemStage).where(ItemStage.unit_kind == "item", ItemStage.unit_id == item_id)).scalars():
        if st.step in path:
            path[st.step] = _status(st)
    story_ids = [s for (s,) in db.execute(select(StoryItem.story_id).where(StoryItem.item_id == item_id))] or ["-"]
    for st in db.execute(select(ItemStage).where(ItemStage.unit_kind == "story",
                                                 ItemStage.unit_id.in_(story_ids))).scalars():
        if st.step in path and path[st.step] != "done":
            path[st.step] = _status(st)
    exts = db.execute(select(Extraction).where(Extraction.story_id.in_(story_ids))).scalars().all()
    if path["extract"] == "missing" and exts:
        path["extract"] = "done" if any(e.status == "ok" for e in exts) else "abstain"
    if db.execute(select(Insight.id).where(Insight.story_id.in_(story_ids)).limit(1)).first():
        path["verify"] = path["revise"] = "done"  # an insight row exists only after verify and revise ran
    return {"item": item_id, "stories": [s for s in story_ids if s != "-"], "path": path}


def first_gap(path: dict[str, str]) -> str | None:
    return next((s for s in STEPS if path.get(s) != "done"), None)


def check(item_id: str, *, alert: bool = True) -> dict[str, Any]:
    with SessionLocal() as db:
        t = trace(db, item_id)
        gap = first_gap(t["path"])
        t.update({"ok": gap is None, "stopped_at": gap})
        if gap and alert:
            from infra.notifications import notify

            notify(f"[ops] canary stopped at {gap}", f"canary {item_id}: {t['path']}", kind="failure",
                   severity="critical", audience="ops", source_kind="canary", dedupe_key=f"canary:{item_id}", db=db)
        db.commit()
    return t


def latest_canary() -> str | None:
    with SessionLocal() as db:
        return db.execute(select(SourceItem.item_id).where(SourceItem.connection_id == CANARY_CONN)
                          .order_by(SourceItem.first_seen_at.desc()).limit(1)).scalar_one_or_none()


def check_latest() -> dict[str, Any]:
    iid = latest_canary()
    if iid is None:
        from infra.notifications import notify

        notify("[ops] canary missing", "no canary item was injected", kind="failure", severity="critical",
               audience="ops", source_kind="canary", dedupe_key=f"canary:none:{datetime.now(timezone.utc).date()}")
        return {"ok": False, "stopped_at": "inject"}
    return check(iid)
