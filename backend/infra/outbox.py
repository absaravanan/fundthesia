"""Transactional outbox for internal events (ARCHITECTURE §4.1a).

``emit`` is called inside the same transaction as the change that caused it, so an event is never lost
and never sent for a change that rolled back. ``process`` claims pending rows with ``SKIP LOCKED`` and
runs one handler per topic; it is a periodic job.

Topics: ``unregistered_name`` · ``new_card_pdf`` · ``identity_changed`` · ``channel_broken`` ·
``register_changed`` (→ reconciler) · ``insight_published`` · ``task_done``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.data_models import Outbox
from db.types import new_id, now

logger = logging.getLogger(__name__)

HANDLERS: dict[str, Callable[[Session, dict[str, Any]], Any]] = {}
# Extra subscribers per topic: other packages hook in (watch matching, delivery, …) without editing this file.
SUBSCRIBERS: dict[str, list[Callable[[Session, dict[str, Any]], Any]]] = {}


def subscribe(topic: str, fn: Callable[[Session, dict[str, Any]], Any] | None = None):
    """``outbox.subscribe("insight_published", fn)`` or as a decorator. Subscribers run after the built-in
    handler, inside the same savepoint: a failing subscriber fails (and retries) the event."""

    def deco(f):
        if f not in SUBSCRIBERS.setdefault(topic, []):
            SUBSCRIBERS[topic].append(f)
        return f

    return deco(fn) if fn is not None else deco


def _fanout(db: Session, topic: str, payload: dict[str, Any]) -> int:
    n = 0
    for fn in list(SUBSCRIBERS.get(topic, [])):
        fn(db, payload)
        n += 1
    return n


def handler(topic: str):
    def deco(fn):
        HANDLERS[topic] = fn
        return fn

    return deco


def emit(db: Session, topic: str, payload: dict[str, Any], *, key: str | None = None) -> Outbox:
    row = Outbox(id=new_id("ob"), topic=topic, key=key, payload=payload, created_at=now())
    db.add(row)
    db.flush()
    return row


def process(db_factory, *, limit: int = 100) -> dict[str, int]:
    stats = {"done": 0, "failed": 0, "no_handler": 0}
    db: Session = db_factory()
    try:
        rows = db.execute(select(Outbox).where(Outbox.processed_at.is_(None), Outbox.attempts < 5)
                          .order_by(Outbox.created_at).limit(limit).with_for_update(skip_locked=True)).scalars().all()
        for row in rows:
            fn = HANDLERS.get(row.topic)
            row.attempts += 1
            if fn is None and not SUBSCRIBERS.get(row.topic):
                stats["no_handler"] += 1
                continue
            try:
                with db.begin_nested():
                    if fn is not None:
                        fn(db, row.payload)
                    _fanout(db, row.topic, row.payload)
                row.processed_at, row.handler, row.error = now(), fn.__name__ if fn else "subscribers", None
                stats["done"] += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("outbox %s %s failed: %s", row.topic, row.id, exc)
                row.error = str(exc)[:1000]
                stats["failed"] += 1
        db.commit()
    finally:
        db.close()
    return stats


@handler("register_changed")
def _reconcile(db: Session, payload: dict[str, Any]) -> None:
    from services.kg.reconcile import reconcile

    reconcile(db, pack=payload.get("pack", "frontier"))


@handler("unregistered_name")
def _candidate(db: Session, payload: dict[str, Any]) -> None:
    from services.kg.discovery import unregistered_name

    unregistered_name(db, payload["name"], kind=payload.get("kind", "person"), insight_id=payload.get("insight_id", ""))


# ---------------------------------------------------------------------------
# Handlers for the remaining topics (ARCHITECTURE §4.1a: each event type maps to one handler)
# ---------------------------------------------------------------------------

_CONTRIB_HEAD = ("contributors", "core contributors", "authors", "acknowledgements", "acknowledgments")
STEALTH_WORDS = ("stealth", "building something", "building ", "founder", "co-founder", "cofounder",
                 "new company", "starting something")


def contributor_names(text: str, *, max_names: int = 500) -> list[str]:
    """Deterministic contributor-list extraction from a model/system card: names listed under a
    Contributors / Authors heading, comma- or line-separated; footnote marks and roles stripped."""
    import re

    lines = (text or "").splitlines()
    out: list[str] = []
    capture = False
    for raw in lines:
        line = raw.strip()
        low = line.lower().strip("#*: ")
        if low in _CONTRIB_HEAD or any(low.startswith(h + ":") for h in _CONTRIB_HEAD):
            capture = True
            rest = line.split(":", 1)[1] if ":" in line else ""
            if not rest.strip():
                continue
            line = rest
        elif capture and (not line or line.startswith("#")):
            if out:
                capture = False
            continue
        if not capture:
            continue
        for part in re.split(r",|;|\band\b|·|\t", line):
            name = re.sub(r"[\*†‡§¶\d]+$", "", re.sub(r"\(.*?\)", "", part)).strip(" .-*")
            words = name.split()
            if 2 <= len(words) <= 4 and all(w[:1].isupper() for w in words if w.isalpha()):
                out.append(name)
        if len(out) >= max_names:
            break
    seen: set[str] = set()
    return [n for n in out if not (n.lower() in seen or seen.add(n.lower()))]


@handler("new_card_pdf")
def _new_card(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """New model/system card ingested → contributor-list extraction → candidates (+ key rule (b) for
    registered people). Payload: ``{lab_id, card (url), item_id?, text?, contributors?}``."""
    from sqlalchemy import select

    from db.kg_models import ContributorScore
    from db.platform_models import SourceItem
    from services.kg.discovery import from_card_contributors
    from services.kg.register import find_by_name

    names = list(payload.get("contributors") or [])
    if not names:
        text = payload.get("text")
        if text is None and payload.get("item_id"):
            item = db.get(SourceItem, payload["item_id"])
            text = item.text if item else ""
        names = contributor_names(text or "")
    lab = payload.get("lab_id")
    known = 0
    for n in names:
        for node in find_by_name(db, n, kinds=["person"]):
            known += 1
            if lab:
                row = db.execute(select(ContributorScore).where(ContributorScore.person_id == node.id,
                                                                ContributorScore.lab_id == lab)).scalar_one_or_none()
                if row is None:
                    db.add(ContributorScore(person_id=node.id, lab_id=lab, card_contributor=True))
                else:
                    row.card_contributor = True
    added = from_card_contributors(db, lab or "", names, payload.get("card") or payload.get("item_id") or "")
    db.flush()
    return {"names": len(names), "registered": known, "candidates": added}


@handler("identity_changed")
def _identity_changed(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Identity snapshot changed → re-resolve, plus a talent-signal check on bio / company.
    Payload: ``{node_id, platform, handle?, changes: {field: {before, after}}, item_id?}``."""
    from services.kg import claims, resolve
    from services.kg.discovery import add_candidate

    node = payload.get("node_id")
    changes = payload.get("changes") or {}
    signals = []
    for field in ("bio", "company", "description", "headline"):
        after = str((changes.get(field) or {}).get("after") or "").lower()
        before = str((changes.get(field) or {}).get("before") or "").lower()
        hit = next((w.strip() for w in STEALTH_WORDS if w in after and w not in before), None)
        if hit:
            signals.append({"field": field, "signal": hit, "after": after[:300]})
    if node:
        for field, ch in changes.items():
            if field in ("company", "bio", "blog", "twitter_username", "name", "location"):
                claims.add(db, entity=node, prop=field, value=(ch or {}).get("after"),
                           source_id=payload.get("item_id") or f"{payload.get('platform')}:profile", reliability="B",
                           author="code:identity_changed")
        for s in signals:
            claims.add(db, entity=node, prop="talent_signal", value=s, source_id=payload.get("item_id"),
                       reliability="C", author="code:identity_changed")
    if signals and node:
        add_candidate(db, kind="stealth", name=f"stealth:{node}", source="talent_signal", linked_entity=node,
                      evidence={"signals": signals, "platform": payload.get("platform")})
    res = resolve.run_resolution(db, actor="code:identity_changed")
    return {"signals": len(signals), "resolution": res}


@handler("channel_broken")
def _channel_broken(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """404 / redirect / silent channel → mark broken, open a repair request, notify ops, and put a
    rediscovery candidate in the register agent's inbox. Payload: ``{channel_id?, connection_id?, reason}``."""
    from sqlalchemy import select

    from db.kg_models import Channel
    from db.platform_models import RepairRequest
    from infra.notifications import notify
    from services.kg.discovery import add_candidate

    ch = db.get(Channel, payload["channel_id"]) if payload.get("channel_id") else None
    if ch is None and payload.get("connection_id"):
        ch = db.execute(select(Channel).where(Channel.connection_id == payload["connection_id"])).scalars().first()
    ref = ch.id if ch else payload.get("connection_id") or "unknown"
    existing = db.execute(select(RepairRequest).where(RepairRequest.ref == ref, RepairRequest.status.in_(
        ("open", "in_progress")))).scalars().first()
    if existing is None:
        db.add(RepairRequest(request_id=new_id("rep"), kind="channel" if ch else "connection", ref=ref,
                             connection_id=(ch.connection_id if ch else payload.get("connection_id")),
                             reason=str(payload.get("reason") or "broken"), details=payload))
    if ch is not None:
        ch.status = "broken"
        add_candidate(db, kind="channel", name=f"{ch.node_id}:{ch.type}", source="channel_broken",
                      linked_entity=ch.node_id, evidence={"reason": payload.get("reason"), "channel": ch.id,
                                                          "config": ch.config})
    db.flush()
    notify(f"Channel broken: {ref}", str(payload.get("reason") or ""), kind="failure", severity="warning",
           audience="ops", source_kind="outbox", source_ref=ref, dedupe_key=f"channel_broken:{ref}", db=db)
    return {"ref": ref, "repair_request": existing is None}


@handler("insight_published")
def _insight_published(db: Session, payload: dict[str, Any]) -> None:
    """Deliver only the canonical shared artifact, without private draft/chat origins."""
    from db.insight_models import Insight
    from infra.notifications import notify

    insight = db.get(Insight, payload.get("insight_id"))
    if insight is None or insight.status not in ("published", "verified", "caveated", "retracted"):
        return
    head = db.scalar(select(Insight.id).where(Insight.story_id == insight.story_id).order_by(Insight.revision.desc()).limit(1))
    if head != insight.id:
        return
    title = "Insight retracted" if insight.status == "retracted" else "Insight corrected" if insight.change_kind == "correction" else "New workspace insight"
    notify(title, insight.claim, kind="insight", audience="all", source_kind="insight", source_ref=insight.id,
           data={"links": [{"label": "Open shared insight", "url": f"/intel/insight/{insight.id}"}]},
           dedupe_key=f"insight:{insight.id}:{insight.revision}", db=db)


@handler("task_done")
def _task_done(db: Session, payload: dict[str, Any]) -> None:
    """Background task finished → notify its owner (subscribers may chain follow-ups)."""
    from infra.notifications import notify

    if payload.get("user_id") or payload.get("audience"):
        notify(f"Task {payload.get('status', 'done')}: {payload.get('title') or payload.get('task_id')}",
               str(payload.get("summary") or "")[:2000], kind="report",
               severity="success" if payload.get("status", "done") in ("done", "succeeded") else "warning",
               user_id=payload.get("user_id"), audience=payload.get("audience"), source_kind="task",
               source_ref=payload.get("task_id"), dedupe_key=f"task_done:{payload.get('task_id')}", db=db)
