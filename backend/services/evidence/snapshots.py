"""Immutable source snapshots. Historical publication claims never redate current bytes."""
from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert

from db.data_models import SourceRevision
from db.types import new_id, now, sha256
from services.workflow.clock import parse_dt


def valid(record):
    data = record.snapshot
    return (isinstance(data, dict) and (record.availability_basis or {}).get("format") == "source-snapshot/v2"
            and data.get("workspace_id") == record.workspace_id and data.get("item_id") == record.item_id
            and sha256(data) == record.content_digest)


def retrospective_eligible(record):
    """Exclude current job-board observations without a documented posting date."""
    if not valid(record):
        return False
    data = record.snapshot
    if data.get("connector_type") == "job_board":
        meta = data.get("meta") or {}
        return bool(meta.get("historical_current_board") and
                    meta.get("date_basis") in {"first_published", "publication_date"})
    return True


def capture(db, item, *, observed_at=None):
    data = {c.name: getattr(item, c.name) for c in item.__table__.columns}
    for key, value in list(data.items()):
        if hasattr(value, "isoformat"):
            data[key] = value.isoformat()
    from db.platform_models import Connection
    connection = db.get(Connection, item.connection_id)
    data["source_scoring"] = {"reliability": next((tag.split(":", 1)[1] for tag in (connection.tags or [])
        if tag.startswith("reliability:")), None)} if connection else {}
    digest = sha256(data)
    meta = item.meta or {}
    public = parse_dt(meta.get("accepted_at") or meta.get("filed_at")) or item.published_at
    db.execute(insert(SourceRevision).values(
        id=new_id("snapshot"), item_id=item.item_id, content_digest=digest,
        observed_at=now(),
        public_available_at=public, availability_basis={"kind": "observed_bytes", "raw_id": item.raw_id, "format": "source-snapshot/v2"},
        snapshot=data,
    ).on_conflict_do_nothing(constraint="uq_source_revision"))
    return digest


def as_of(db, item, clock):
    """Rehydrate immutable normalized bytes, never today's edited SourceItem, for a replay."""
    from types import SimpleNamespace

    from sqlalchemy import select

    if not clock or not clock.is_replay:
        return item
    records = list(db.execute(select(SourceRevision).where(SourceRevision.item_id == item.item_id)
                             .order_by(SourceRevision.observed_at.desc())).scalars())
    if not records:
        # Legacy mutable bytes cannot establish an original historical representation.
        return None
    for record in records:
        if not valid(record):
            continue
        data = dict(record.snapshot)
        for key in ("published_at", "available_at", "first_seen_at", "updated_at", "fetched_at"):
            if key in data:
                data[key] = parse_dt(data[key])
        row = SimpleNamespace(**data)
        if clock.mode == "retrospective":
            if not retrospective_eligible(record):
                continue
            if record.observed_at <= clock.capture_cutoff and clock.visible(row):
                row.meta = {**(row.meta or {}), "retrospective": {
                    "source_revision": record.id, "observed_at": record.observed_at.isoformat(),
                    "capture_cutoff": clock.capture_cutoff.isoformat(),
                    "original_available_at": row.available_at.isoformat() if row.available_at else None,
                    "limitation": "Later-captured public content; not evidence of historical live detection or original text version."}}
                row.available_at = row.published_at
                return row
            continue
        if record.observed_at <= clock.as_of and clock.visible(row):
            return row
    return None


def ids_in_window(db, clock, *, item_ids=None) -> list[str]:
    """Find eligible revisions, optionally restricting an already selected source batch."""
    from sqlalchemy import select

    lo, hi = clock.window()
    if clock.mode == "retrospective":
        query = select(SourceRevision).where(SourceRevision.observed_at <= clock.capture_cutoff,
            SourceRevision.public_available_at > lo, SourceRevision.public_available_at <= hi)
    else:
        query = select(SourceRevision).where(SourceRevision.observed_at <= hi, SourceRevision.observed_at > lo)
    if item_ids is not None:
        query = query.where(SourceRevision.item_id.in_(item_ids))
    records = db.execute(query).scalars()
    if clock.mode == "retrospective":
        return sorted({r.item_id for r in records if retrospective_eligible(r)})
    return sorted({r.item_id for r in records})


def for_evidence(db, evidence, as_of=None):
    """Resolve the source bytes known at extraction, not a subsequently refreshed item."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from sqlalchemy import select

    from db.platform_models import SourceItem

    if not evidence.source_item_id:
        return None
    cutoff = min(as_of or datetime.now(timezone.utc), evidence.created_at)
    meta = evidence.meta or {}

    def matches(item):
        return (item.available_at is not None and item.available_at <= cutoff
                and item.fetched_at <= cutoff
                and (not meta.get("source_content_hash") or item.content_hash == meta["source_content_hash"])
                and (not meta.get("source_text_digest") or sha256(item.text or "") == meta["source_text_digest"]))

    item = db.get(SourceItem, evidence.source_item_id)
    if item is not None and item.updated_at <= cutoff and matches(item):
        return item
    rows = db.execute(select(SourceRevision).where(SourceRevision.item_id == evidence.source_item_id,
                                                    SourceRevision.observed_at <= cutoff)
                      .order_by(SourceRevision.observed_at.desc())).scalars()
    for row in rows:
        if not valid(row):
            continue
        data = dict(row.snapshot)
        for key in ("published_at", "available_at", "first_seen_at", "updated_at", "fetched_at"):
            if key in data:
                data[key] = parse_dt(data[key])
        source = SimpleNamespace(**data)
        if matches(source):
            return source
    return None
