"""Evidence store: content-addressed ``ev-<sha8>`` IDs assigned by the harness, never by a model.

    ev = evidence.put(db, kind="quote", value="…exact words…", source_item_id=item.item_id,
                      span=(120, 168), producer="step:extract", run_id=ctx.run_id)

The same content from the same source always gets the same ID, so re-runs and replays are idempotent.
``resolve_ref("prev:ev-1a2b3c4d.close")`` reads a field from a stored tool result (TOOLS §1).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.data_models import Evidence
from db.platform_models import SourceItem
from db.types import sha256
from infra.workspace import current_scope

KINDS = ("quote", "number", "table", "tool_result", "feature", "date")


class EvidenceError(ValueError):
    pass


def make_id(kind: str, value: Any, source_item_id: str | None, span: tuple[int, int] | None, producer: str,
            inputs: Iterable[str] = (), *, unit: str | None = None, snapshot: dict | None = None,
            visibility: str = "workspace") -> str:
    scope = current_scope()
    isolation = {}
    if scope.workspace_id != "frontier":
        isolation["workspace_id"] = scope.workspace_id
    if visibility == "private":
        isolation["owner_id"] = scope.user_id
    return "ev-" + sha256({**isolation,"k": kind, "v": value, "s": source_item_id, "sp": list(span) if span else None,
                           "p": producer, "i": sorted(inputs), "unit": unit, "snapshot": snapshot or {}})


def put(db: Session, *, kind: str, value: Any, producer: str, source_item_id: str | None = None,
        span: tuple[int, int] | None = None, unit: str | None = None, url: str | None = None,
        published_at: datetime | None = None, available_at: datetime | None = None, inputs: Iterable[str] = (),
        run_id: str | None = None, meta: dict | None = None, visibility: str | None = None) -> Evidence:
    from infra.workspace import CURRENT_WORKFLOW_PRIVATE
    requested_visibility = visibility
    personal = CURRENT_WORKFLOW_PRIVATE.get() or (producer.startswith("tool:") and current_scope().user_id not in (None, "system"))
    visibility = visibility or ("private" if personal else "workspace")
    if visibility not in ("private", "workspace"):
        raise EvidenceError("invalid evidence visibility")
    if kind not in KINDS:
        raise EvidenceError(f"evidence kind {kind!r}")
    inputs = list(inputs)
    if source_item_id and (published_at is None or available_at is None or url is None):
        item = db.get(SourceItem, source_item_id)
        if item is not None:
            published_at = published_at or item.published_at
            available_at = available_at or item.available_at
            url = url or item.url
    meta = dict(meta or {})
    if source_item_id:
        item = db.get(SourceItem, source_item_id)
        if item is None:
            raise EvidenceError(f"unknown source item {source_item_id}")
        from services.evidence.snapshots import as_of
        from services.workflow.clock import CURRENT_CLOCK
        item = as_of(db, item, CURRENT_CLOCK.get())
        if item is None:
            raise EvidenceError("source snapshot is not visible to this run")
        if CURRENT_CLOCK.get() and CURRENT_CLOCK.get().is_replay:
            published_at, available_at, url = item.published_at, item.available_at, item.url
        text = item.text or ""
        meta.update({"source_content_hash": item.content_hash, "raw_id": item.raw_id,
                     "source_text_digest": sha256(text), "normalization_version": "quotes-nfkc-v1"})
        if (item.meta or {}).get("retrospective"):
            meta["retrospective"] = item.meta["retrospective"]
        if kind == "quote":
            from services.verify.quotes import normalise

            pinned = normalise(text)
            quote = normalise(value) if isinstance(value, str) else ""
            if not quote or quote not in pinned:
                raise EvidenceError("quote does not match the pinned source text")
            # Retain an immutable text representation and its quote span, even if SourceItem is refreshed.
            start = pinned.index(quote)
            meta["quote_snapshot"] = {"text": pinned, "digest": sha256(pinned), "start": start,
                                      "end": start + len(quote), "normalization_version": "quotes-nfkc-v1"}
            if span is not None and text[span[0]:span[1]] != value:
                raise EvidenceError("quote offsets do not match source text")
            if span is None and value in text:
                start = text.index(value)
                span = (start, start + len(value))
    if inputs:
        parents = [db.get(Evidence, i) for i in inputs]
        dates = [p.available_at for p in parents if p is not None and p.available_at is not None]
        if len(dates) != len(inputs):
            raise EvidenceError("all parent evidence must have an availability timestamp")
        if any(p.visibility == "private" for p in parents):
            if requested_visibility == "workspace":
                raise EvidenceError("private evidence cannot become shared through a derived result")
            visibility = "private"
        available_at = max([*dates, *([available_at] if available_at else [])])
    eid = make_id(kind, value, source_item_id, span, producer, inputs, unit=unit, snapshot=meta, visibility=visibility)
    row = db.get(Evidence, eid)
    if row is not None:
        return row
    row = Evidence(id=eid, visibility=visibility, kind=kind, value=value, unit=unit, source_item_id=source_item_id,
                   span_start=span[0] if span else None, span_end=span[1] if span else None, url=url,
                   published_at=published_at, available_at=available_at, producer=producer, inputs=inputs,
                   run_id=run_id, meta=meta or {})
    db.add(row)
    db.flush()
    return row


def get(db: Session, eid: str) -> Evidence | None:
    from fastapi import HTTPException

    from services.evidence.access import require_private_access
    row = db.get(Evidence, eid)
    if row is not None:
        try:
            require_private_access(db, row)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            return None
    return row


def get_many(db: Session, ids: Iterable[str]) -> dict[str, Evidence]:
    ids = list(set(ids))
    if not ids:
        return {}
    # Preserve input batching; enforce current private-source access before a
    # caller can format captured values, context or footnotes.
    from fastapi import HTTPException

    from services.evidence.access import require_private_access
    result = {}
    for row in db.execute(select(Evidence).where(Evidence.id.in_(ids))).scalars():
        try:
            require_private_access(db, row)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            continue
        result[row.id] = row
    return result


def visible(ev: Evidence, as_of: datetime) -> bool:
    return ev.available_at is not None and ev.available_at <= as_of


def resolve_ref(db: Session, ref: str) -> Any:
    """``prev:ev-xxxxxxxx.path.to.field`` → the value at that path of a stored evidence value."""
    if not ref.startswith("prev:"):
        return ref
    body = ref[5:]
    eid, _, path = body.partition(".")
    ev = get(db, eid)
    if ev is None:
        raise EvidenceError(f"unknown evidence {eid}")
    cur: Any = ev.value
    for part in [p for p in path.split(".") if p]:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            raise EvidenceError(f"{ref}: no field {part!r}")
    return cur


def serialise(ev: Evidence) -> dict[str, Any]:
    return {"id": ev.id, "kind": ev.kind, "value": ev.value, "unit": ev.unit, "source_item_id": ev.source_item_id,
            "span": [ev.span_start, ev.span_end] if ev.span_start is not None else None, "url": ev.url,
            "published_at": ev.published_at.isoformat() if ev.published_at else None,
            "available_at": ev.available_at.isoformat() if ev.available_at else None, "producer": ev.producer,
            "inputs": ev.inputs, "meta": ev.meta, "trust": "untrusted_data"}
