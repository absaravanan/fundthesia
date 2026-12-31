"""Shared connector runtime: check, discover, and incremental sync.

Ingestion rules (carried over from asendia_jam):

* store the raw payload before parsing (``raw_items``)
* upsert normalised items idempotently on (connection, stream, external_id),
  bumping ``version`` only when the content hash changes
* commit records + snapshots first, *then* advance the cursor
* a record that fails to normalise goes to the dead-letter queue; the sync
  continues
* rate limits are shared token buckets per connector type (Redis)
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert

from db.base import SessionLocal
from db.platform_models import (
    Connection,
    ConnectionStream,
    ConnectorRun,
    RawItem,
    SourceCursor,
    SourceItem,
    SourceSnapshot,
)
from infra.connectors.base import (
    BudgetExceeded,
    ChangeBatch,
    CheckResult,
    ConnectorContext,
    ConnectorError,
    DiscoveredStream,
    ErrorClass,
    Item,
    NoData,
    NotConfigured,
    RawRecord,
    SnapshotReader,
    SourceConnector,
    Unavailable,
    stable_hash,
)
from infra.connectors.http import ConnectorHttp
from infra.connectors.registry import get_connector_class
from infra.connectors.secrets import decrypt_all
from infra.connectors.standard import available_at as std_available_at
from infra.connectors.standard import to_standard

logger = logging.getLogger(__name__)

BLOB_THRESHOLD = 32_000  # characters; larger text/html/bytes fields go to object storage
_BLOB_FIELDS = ("html", "content", "text", "body", "markdown", "pdf_text", "raw", "bytes_b64")


def offload_large_fields(payload: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Raw bytes go to the blob store keyed by content hash (design: ``raw_items`` keeps metadata).

    Every raw payload is written whole as one blob (``blob_key``; identical payloads dedupe to the same key).
    ``raw_items.payload`` keeps the payload minus fields over ``BLOB_THRESHOLD`` characters, which are
    replaced by a ``_blob`` pointer; :func:`hydrate_payload` restores them for replays.
    """
    import json as _json

    from services.files.blobs import put_bytes

    data = _json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    key = put_bytes(data, ext="json")
    big = sorted(k for k, v in payload.items() if k in _BLOB_FIELDS and isinstance(v, str) and len(v) > BLOB_THRESHOLD)
    if not big:
        return payload, key
    slim = {k: v for k, v in payload.items() if k not in big}
    slim["_blob"] = {"key": key, "fields": big}
    return slim, key


def hydrate_payload(payload: dict[str, Any], blob_key: str | None = None) -> dict[str, Any]:
    """Inverse of :func:`offload_large_fields`: put offloaded fields back from the blob store."""
    ptr = (payload or {}).get("_blob")
    if not ptr:
        return payload
    import json as _json

    from services.files.blobs import get_bytes

    full = _json.loads(get_bytes(ptr.get("key") or blob_key))
    out = {k: v for k, v in payload.items() if k != "_blob"}
    for f in ptr.get("fields") or []:
        if f in full:
            out[f] = full[f]
    return out


def record_coverage_gap(connection_id: str, stream: str, exc: Exception, since: datetime | None,
                        kind: str = "no_data") -> None:
    from db.data_models import CoverageGap
    from db.types import new_id

    start, end = (getattr(exc, "window", None) or (since, utcnow()))
    db = SessionLocal()
    try:
        db.add(CoverageGap(id=new_id("gap"), source=connection_id, stream=stream, subject=getattr(exc, "subject", None),
                           window_start=start, window_end=end or utcnow(), reason=str(exc)[:2000], kind=kind))
        db.commit()
    finally:
        db.close()


_TRACKING_PARAMS = ("utm_", "ref", "fbclid", "gclid", "mc_cid", "mc_eid")

# Tests can route every connector's HTTP through an httpx.MockTransport.
HTTP_TRANSPORT_OVERRIDE = None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def canonicalize_url(url: str | None) -> str | None:
    """Lower-case host, drop fragments, tracking params and trailing slashes."""
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url
    query = "&".join(
        q for q in parts.query.split("&") if q and not any(q.lower().startswith(p) for p in _TRACKING_PARAMS)
    )
    path = parts.path.rstrip("/") or "/"
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    netloc = host + (f":{parts.port}" if parts.port and parts.port not in (80, 443) else "")
    return urlunsplit(((parts.scheme or "https").lower(), netloc, path, query, ""))


# ---------------------------------------------------------------------------
# Snapshot store
# ---------------------------------------------------------------------------


class DbSnapshots(SnapshotReader):
    def __init__(self, connection_id: str, prefix: str = ""):
        self.connection_id = connection_id
        self.prefix = prefix

    async def get(self, stream: str, key: str) -> Any | None:
        def _get():
            db = SessionLocal()
            try:
                row = db.get(SourceSnapshot, (self.connection_id, self.prefix + stream, key))
                return row.content if row else None
            finally:
                db.close()

        return await asyncio.to_thread(_get)


# ---------------------------------------------------------------------------
# Building a connector from a connection row
# ---------------------------------------------------------------------------


@dataclass
class LoadedConnection:
    connection_id: str
    connector_type: str
    config: dict[str, Any]
    secrets: dict[str, Any]
    streams: list[dict[str, Any]]


def load_connection(connection_id: str) -> LoadedConnection:
    db = SessionLocal()
    try:
        row = db.get(Connection, connection_id)
        if row is None:
            raise KeyError(f"Connection {connection_id} not found")
        streams = (
            db.query(ConnectionStream).filter(ConnectionStream.connection_id == connection_id).all()
        )
        return LoadedConnection(
            connection_id=row.connection_id,
            connector_type=row.connector_type,
            config=dict(row.config or {}),
            secrets=decrypt_all(row.secrets),
            streams=[
                {"stream": s.stream, "enabled": s.enabled, "sync_mode": s.sync_mode, "cursor_field": s.cursor_field}
                for s in streams
            ],
        )
    finally:
        db.close()


def build_connector(
    connector_type: str,
    config: dict[str, Any],
    secrets: dict[str, Any],
    *,
    connection_id: str = "adhoc",
    backfill_days: int | None = None,
    max_records: int | None = None,
) -> SourceConnector:
    cls = get_connector_class(connector_type)
    spec = cls.spec
    user_agent = config.get("user_agent") if isinstance(config.get("user_agent"), str) else None
    http = ConnectorHttp(
        rate_key=f"{spec.type}",
        rate_limit=spec.rate_limit,
        user_agent=user_agent,
        timeout_s=float(config.get("http_timeout_s") or 30),
        transport=HTTP_TRANSPORT_OVERRIDE,
        max_retries=0 if HTTP_TRANSPORT_OVERRIDE is not None else 3,
    )
    if spec.cost == "paid" and HTTP_TRANSPORT_OVERRIDE is None:
        import os

        # Prices/upper billing bounds are operator-owned deployment settings, not agent-editable source config.
        http.billing = {"source": connection_id, "category": f"connector:{connector_type}",
                        "upper_usd": os.getenv(f"CONNECTOR_MAX_REQUEST_USD_{connector_type.upper()}")}
    ctx = ConnectorContext(
        connection_id=connection_id,
        http=http,
        snapshots=DbSnapshots(connection_id),
        backfill_days=backfill_days,
        max_records=max_records,
        logger=logger,
    )
    return cls(config, secrets, ctx)


async def _close(connector: SourceConnector) -> None:
    try:
        await connector.aclose()
    finally:
        await connector.ctx.http.aclose()


# ---------------------------------------------------------------------------
# Check / discover
# ---------------------------------------------------------------------------


async def check_config(connector_type: str, config: dict[str, Any], secrets: dict[str, Any]) -> CheckResult:
    connector = build_connector(connector_type, config, secrets)
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(connector.check(), timeout=60)
    except Exception as exc:
        cls = connector.classify_error(exc)
        result = CheckResult(ok=False, message=str(exc) or type(exc).__name__, details={"error_class": cls.value})
    finally:
        await _close(connector)
    result.details.setdefault("latency_ms", int((time.monotonic() - started) * 1000))
    return result


async def check_connection(connection_id: str) -> CheckResult:
    loaded = await asyncio.to_thread(load_connection, connection_id)
    result = await check_config(loaded.connector_type, loaded.config, loaded.secrets)

    def _save():
        db = SessionLocal()
        try:
            row = db.get(Connection, connection_id)
            row.last_check_at = utcnow()
            row.last_check_ok = result.ok
            row.last_check_message = result.message[:2000]
            if result.ok and row.status in ("untested", "failing"):
                row.status = "healthy"
            elif not result.ok:
                row.status = "failing"
            db.commit()
        finally:
            db.close()

    await asyncio.to_thread(_save)
    return result


async def discover_connection(connection_id: str) -> list[DiscoveredStream]:
    """Refresh the catalog; keeps the user's enabled/sync_mode choices."""
    loaded = await asyncio.to_thread(load_connection, connection_id)
    connector = build_connector(loaded.connector_type, loaded.config, loaded.secrets, connection_id=connection_id)
    try:
        streams = await asyncio.wait_for(connector.discover(), timeout=120)
    finally:
        await _close(connector)

    def _save():
        db = SessionLocal()
        try:
            existing = {
                s.stream: s
                for s in db.query(ConnectionStream).filter(ConnectionStream.connection_id == connection_id)
            }
            seen = set()
            for d in streams:
                seen.add(d.name)
                row = existing.get(d.name)
                if row is None:
                    row = ConnectionStream(connection_id=connection_id, stream=d.name, enabled=d.enabled)
                    db.add(row)
                    row.sync_mode = d.sync_mode
                    row.cursor_field = d.cursor_field
                row.primary_key = d.primary_key
                row.json_schema = d.json_schema
                row.metadata_ = d.metadata
                row.description = d.description
                row.discovered_at = utcnow()
            for name, row in existing.items():
                if name not in seen:
                    row.metadata_ = {**(row.metadata_ or {}), "missing_since": utcnow().isoformat()}
            db.commit()
        finally:
            db.close()

    await asyncio.to_thread(_save)
    return streams


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------


@dataclass
class SyncStats:
    batches: int = 0
    fetched: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    dead_lettered: int = 0
    requests: int = 0
    streams: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "batches": self.batches,
            "fetched": self.fetched,
            "new": self.new,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "dead_lettered": self.dead_lettered,
            "requests": self.requests,
            "streams": self.streams,
            "errors": self.errors[:20],
        }


def _commit_batch(
    *,
    connection_id: str,
    connector_type: str,
    stream: str,
    batch: ChangeBatch,
    normalized: list[tuple[RawRecord, list[Item]]],
    run_id: str,
    backfill_since: datetime | None = None,
    cursor_stream: str | None = None,
) -> dict[str, int]:
    """One transaction: raw capture, item upserts, snapshots, then the cursor.

    ``backfill_since``: new items published inside the backfill window keep their publish date as ``available_at``
    (updates to items already seen keep the observation rule)."""
    counts = {"new": 0, "updated": 0, "unchanged": 0}
    now = utcnow()
    db = SessionLocal()
    try:
        latest_item_at: datetime | None = None
        for record, items in normalized:
            raw_hash = record.content_hash
            raw_id = str(uuid.uuid4())
            payload, blob_key = offload_large_fields(record.payload)
            db.execute(
                insert(RawItem)
                .values(
                    raw_id=raw_id,
                    connection_id=connection_id,
                    stream=record.stream or stream,
                    external_id=record.external_id,
                    content_hash=raw_hash,
                    payload=payload,
                    blob_key=blob_key,
                    fetched_at=record.fetched_at,
                    run_id=run_id,
                )
                .on_conflict_do_nothing(constraint="uq_raw_items_version")
            )
            # ON CONFLICT may have reused an earlier immutable raw record.
            raw_id = db.query(RawItem.raw_id).filter(
                RawItem.connection_id == connection_id, RawItem.stream == (record.stream or stream),
                RawItem.external_id == record.external_id, RawItem.content_hash == raw_hash,
            ).scalar()
            for item in items:
                item_stream = item.stream or record.stream or stream
                h = item.content_hash()
                existing = (
                    db.query(SourceItem.item_id, SourceItem.content_hash)
                    .filter(
                        SourceItem.connection_id == connection_id,
                        SourceItem.stream == item_stream,
                        SourceItem.external_id == item.external_id,
                    )
                    .first()
                )
                std_kind, std = to_standard(connector_type, item)
                values = dict(
                    std_kind=std_kind,
                    std=std,
                    available_at=std_available_at(item, now),
                    kind=item.kind,
                    url=item.url,
                    canonical_url=canonicalize_url(item.url),
                    title=item.title,
                    text=item.text,
                    authors=item.authors or [],
                    published_at=item.published_at,
                    content_hash=h,
                    raw_id=raw_id,
                    meta=item.meta or {},
                    updated_at=now,
                )
                if existing is None:
                    db.execute(
                        insert(SourceItem)
                        .values(
                            item_id=str(uuid.uuid4()),
                            connection_id=connection_id,
                            connector_type=connector_type,
                            stream=item_stream,
                            external_id=item.external_id,
                            fetched_at=now,
                            first_seen_at=now,
                            version=1,
                            **{**values, "available_at": std_available_at(item, now, backfill_since=backfill_since)},
                        )
                        .on_conflict_do_nothing(constraint="uq_items_identity")
                    )
                    counts["new"] += 1
                    if item.published_at and (latest_item_at is None or item.published_at > latest_item_at):
                        latest_item_at = item.published_at
                elif existing.content_hash != h:
                    from services.evidence.snapshots import capture

                    previous = db.get(SourceItem, existing.item_id)
                    capture(db, previous)
                    db.query(SourceItem).filter(SourceItem.item_id == existing.item_id).update(
                        {**values, "version": SourceItem.version + 1}, synchronize_session=False
                    )
                    counts["updated"] += 1
                else:
                    counts["unchanged"] += 1
                from services.evidence.snapshots import capture

                db.flush()
                observed = db.query(SourceItem).filter(
                    SourceItem.connection_id == connection_id, SourceItem.stream == item_stream,
                    SourceItem.external_id == item.external_id,
                ).populate_existing().one()
                capture(db, observed, observed_at=now)

        for snap in batch.snapshots:
            snap_stream = snap.stream or stream
            if cursor_stream and cursor_stream != stream:
                snap_stream = cursor_stream.removesuffix(stream) + snap_stream
            prev = db.get(SourceSnapshot, (connection_id, snap_stream, snap.key))
            if prev is None:
                db.add(
                    SourceSnapshot(
                        connection_id=connection_id,
                        stream=snap_stream,
                        key=snap.key,
                        content=snap.content,
                        content_hash=snap.content_hash,
                        captured_at=now,
                    )
                )
            elif prev.content_hash != snap.content_hash:
                prev.previous_hash = prev.content_hash
                prev.content = snap.content
                prev.content_hash = snap.content_hash
                prev.captured_at = now

        # Cursor last, in the same transaction: it can never run ahead of the data.
        db.execute(
            insert(SourceCursor)
            .values(connection_id=connection_id, stream=cursor_stream or stream, cursor=batch.cursor, watermark_at=now, updated_at=now)
            .on_conflict_do_update(
                index_elements=["connection_id", "stream"],
                set_={"cursor": batch.cursor, "watermark_at": now, "updated_at": now},
            )
        )
        if connector_type == "x" and batch.cursor.get("usage"):
            db.execute(insert(SourceCursor).values(connection_id=connection_id, stream="__x_usage__",
                cursor={"usage": batch.cursor["usage"]}, watermark_at=now, updated_at=now).on_conflict_do_update(
                index_elements=["connection_id", "stream"],
                set_={"cursor": {"usage": batch.cursor["usage"]}, "watermark_at": now, "updated_at": now}))
        if counts["new"]:
            conn = db.get(Connection, connection_id)
            conn.last_item_at = now
        db.commit()
        return counts
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _load_cursor(connection_id: str, stream: str) -> dict[str, Any]:
    db = SessionLocal()
    try:
        row = db.get(SourceCursor, (connection_id, stream))
        return dict(row.cursor or {}) if row else {}
    finally:
        db.close()


def _start_run(connection_id: str, trigger: str, schedule_run_id: str | None) -> str:
    db = SessionLocal()
    try:
        run_id = str(uuid.uuid4())
        db.add(
            ConnectorRun(
                run_id=run_id,
                connection_id=connection_id,
                trigger=trigger,
                schedule_run_id=schedule_run_id,
                status="running",
                started_at=utcnow(),
            )
        )
        db.commit()
        return run_id
    finally:
        db.close()


def _finish_run(connection_id: str, run_id: str, status: str, stats: SyncStats, error: str | None) -> None:
    db = SessionLocal()
    try:
        run = db.get(ConnectorRun, run_id)
        run.status = status
        run.finished_at = utcnow()
        run.stats = stats.to_dict()
        run.error = error
        conn = db.get(Connection, connection_id)
        conn.last_sync_at = utcnow()
        if status in ("succeeded", "partial"):
            conn.last_success_at = utcnow()
            conn.consecutive_failures = 0
            conn.status = "healthy" if status == "succeeded" else "degraded"
        else:
            conn.consecutive_failures = (conn.consecutive_failures or 0) + 1
            conn.status = "failing"
        db.commit()
    finally:
        db.close()


def _selected_streams(loaded: LoadedConnection, connector: SourceConnector, only: list[str] | None) -> list[str]:
    declared = [s.name for s in connector.spec.streams]
    catalog = {s["stream"]: s for s in loaded.streams}
    if catalog:
        names = [name for name, s in catalog.items() if s["enabled"] and s["sync_mode"] != "tool"]
    else:
        names = declared
    if only:
        names = [n for n in names if n in only] or [n for n in only if n in declared or n in catalog]
    return names


async def sync_connection(connection_id: str, **kwargs) -> dict[str, Any]:
    """Serialize each connection's cursor and paid-read accounting across live/history runs."""
    from db.base import engine
    key = int(stable_hash(f"connector-sync:{connection_id}")[:15], 16)
    lock = engine.connect()
    acquired = False
    try:
        acquired = bool(lock.execute(text("select pg_try_advisory_lock(:key)"), {"key": key}).scalar())
        if not acquired:
            raise ConnectorError("Connection already collecting; retry after its current run", ErrorClass.RETRYABLE)
        return await _sync_connection(connection_id, **kwargs)
    finally:
        if acquired:
            lock.execute(text("select pg_advisory_unlock(:key)"), {"key": key})
        lock.close()


async def _sync_connection(
    connection_id: str,
    *,
    trigger: str = "manual",
    schedule_run_id: str | None = None,
    streams: list[str] | None = None,
    backfill_days: int | None = None,
    max_records: int | None = None,
    _chain: tuple[str, ...] = (),
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    historical_scope: str | None = None,
) -> dict[str, Any]:
    """Run one incremental pass over the connection's enabled streams."""
    from infra.jobs.runtime import record_dead_letter

    if historical_scope and (not window_start or not window_end or window_start >= window_end):
        raise ValueError("historical collection requires a fixed start < end interval")
    if (window_start or window_end) and not historical_scope:
        raise ValueError("fixed historical windows require an isolated historical_scope")
    loaded = await asyncio.to_thread(load_connection, connection_id)
    connector = build_connector(
        loaded.connector_type,
        loaded.config,
        loaded.secrets,
        connection_id=connection_id,
        backfill_days=backfill_days,
        max_records=max_records,
    )
    connector.ctx.window_start, connector.ctx.window_end = window_start, window_end
    connector.ctx.historical_scope = historical_scope
    historical_prefix = f"hist:{stable_hash([historical_scope, window_start, window_end])[:20]}:" if historical_scope else ""
    if historical_scope:
        connector.ctx.snapshots = DbSnapshots(connection_id, historical_prefix)
    run_id = await asyncio.to_thread(_start_run, connection_id, trigger, schedule_run_id)
    stats = SyncStats()
    status = "succeeded"
    fatal: str | None = None
    since = window_start or (utcnow() - timedelta(days=backfill_days) if backfill_days else None)
    unavailable: list[tuple[str, Unavailable]] = []

    try:
        for stream in _selected_streams(loaded, connector, streams):
            s_stats = stats.streams.setdefault(stream, {"fetched": 0, "new": 0, "updated": 0, "errors": 0})
            if max_records and stats.fetched >= max_records:
                s_stats.update({"record_cap_reached": True, "window_covered": False})
                continue  # never spend another request after the connection-wide page boundary cap
            stream_fetched = 0
            cursor_stream = historical_prefix + stream
            cursor = await asyncio.to_thread(_load_cursor, connection_id, cursor_stream)
            if loaded.connector_type == "x":
                shared = await asyncio.to_thread(_load_cursor, connection_id, "__x_usage__")
                live = await asyncio.to_thread(_load_cursor, connection_id, stream)
                usage = [c.get("usage") or {} for c in (shared, live, cursor)]
                current = [u for u in usage if u.get("month") == utcnow().strftime("%Y-%m")]
                if current:
                    cursor["usage"] = max(current, key=lambda u: int(u.get("reads", 0)))
            catalog_entry = next((c for c in loaded.streams if c["stream"] == stream), None)
            if catalog_entry and catalog_entry.get("cursor_field") and not cursor.get("cursor_field"):
                cursor["cursor_field"] = catalog_entry["cursor_field"]
            try:
                async for batch in connector.list_changes(stream, since=since, cursor=cursor):
                    stats.batches += 1
                    normalized: list[tuple[RawRecord, list[Item]]] = []
                    for record in batch.records:
                        stream_fetched += 1
                        stats.fetched += 1
                        s_stats["fetched"] += 1
                        try:
                            items = connector.normalize(record)
                            if historical_scope:
                                eligible = []
                                for item in items:
                                    if item.published_at is None:
                                        s_stats["undated_excluded"] = s_stats.get("undated_excluded", 0) + 1
                                    elif window_start <= item.published_at < window_end:
                                        item.meta = {**item.meta, "historical_capture": {"scope": historical_scope,
                                            "window_start": window_start.isoformat(), "window_end": window_end.isoformat(),
                                            "captured_at": record.fetched_at.isoformat(),
                                            "note": "Retrospective capture; publication time is not historical observation proof."}}
                                        eligible.append(item)
                                    else:
                                        s_stats["outside_window_excluded"] = s_stats.get("outside_window_excluded", 0) + 1
                                items = eligible
                            normalized.append((record, items))
                        except Exception as exc:  # bad record → DLQ, keep going
                            stats.dead_lettered += 1
                            s_stats["errors"] += 1
                            await asyncio.to_thread(
                                record_dead_letter,
                                source_kind="connector_record",
                                source_ref=connection_id,
                                stream=stream,
                                external_id=record.external_id,
                                payload={"raw": record.payload, "run_id": run_id},
                                error=exc,
                                error_class=connector.classify_error(exc).value,
                            )
                    counts = await asyncio.to_thread(
                        _commit_batch,
                        connection_id=connection_id,
                        connector_type=loaded.connector_type,
                        stream=stream,
                        batch=batch,
                        normalized=normalized,
                        run_id=run_id,
                        backfill_since=since,
                        cursor_stream=cursor_stream,
                    )
                    for k, v in counts.items():
                        setattr(stats, k, getattr(stats, k) + v)
                    s_stats["new"] += counts["new"]
                    s_stats["updated"] += counts["updated"]
                    if batch.stats:  # connector-reported stream stats, e.g. window coverage
                        s_stats.update(batch.stats)
                    if max_records and stats.fetched >= max_records:
                        s_stats.update({"record_cap_reached": True, "window_covered": False})
                        break
                if stream_fetched == 0 and since is not None and connector.spec.supports_backfill and not historical_scope:
                    # an explicit window that came back empty is a coverage gap, never "no news"
                    raise connector.no_data(stream, since=since)
            except BudgetExceeded as exc:
                s_stats.update({"budget_stopped": True, "window_covered": False})
                stats.errors.append(f"{stream}: {exc}")
                status = "partial"
            except NotConfigured as exc:
                s_stats["skipped"] = str(exc)
                if historical_scope:
                    status = "partial"
            except NoData as exc:
                s_stats["coverage_gap"] = str(exc)
                await asyncio.to_thread(record_coverage_gap, connection_id, stream, exc, since)
            except Unavailable as exc:
                s_stats["unavailable"] = str(exc)[:300]
                unavailable.append((stream, exc))
                if historical_scope:
                    status = "partial"
            except Exception as exc:
                error_class = connector.classify_error(exc)
                stats.errors.append(f"{stream}: {error_class.value}: {exc}")
                s_stats["errors"] += 1
                status = "partial"
                if error_class in (ErrorClass.AUTH,):
                    fatal = str(exc)
                    break
                if error_class in (ErrorClass.RETRYABLE, ErrorClass.RATE_LIMITED) and len(
                    _selected_streams(loaded, connector, streams)
                ) == 1:
                    fatal = str(exc)
    except asyncio.CancelledError:
        stats.errors.append("collection interrupted; committed cursor can resume")
        await asyncio.to_thread(_finish_run, connection_id, run_id, "partial", stats, "collection interrupted")
        raise
    finally:
        stats.requests = connector.ctx.http.request_count
        await _close(connector)

    if unavailable and not historical_scope:
        fb = await _fall_through(loaded, unavailable, since, trigger=trigger, backfill_days=backfill_days,
                                 max_records=max_records, chain=(*_chain, connection_id))
        stats.streams.setdefault("_fallbacks", {}).update(fb)
        unserved = [st for st, _ in unavailable if not fb.get(st, {}).get("served_by")]
        if unserved:
            status = "partial"
            for st, exc in unavailable:
                if st in unserved:
                    stats.errors.append(f"{st}: unavailable: {exc}")
            if len(unserved) == len(_selected_streams(loaded, connector, streams)) and not (stats.new or stats.updated):
                fatal = fatal or str(unavailable[0][1])
    if fatal and stats.new == 0 and stats.updated == 0:
        status = "failed"
    await asyncio.to_thread(_finish_run, connection_id, run_id, status, stats, fatal or ("; ".join(stats.errors) or None))
    result = {"run_id": run_id, "status": status, **stats.to_dict()}
    if historical_scope:
        result["historical_scope"] = historical_scope
        result["window"] = {"start": window_start.isoformat(), "end": window_end.isoformat()}
    if status == "failed":
        raise ConnectorError(f"Sync failed for {connection_id}: {fatal}", ErrorClass.RETRYABLE)
    return result


def fallbacks_for(loaded: LoadedConnection) -> list[str]:
    """Connections to try, in order, when this one is ``Unavailable`` (``config.fallbacks``)."""
    return [c for c in (loaded.config.get("fallbacks") or []) if isinstance(c, str) and c]


async def _fall_through(loaded: LoadedConnection, unavailable: list[tuple[str, Unavailable]],
                        since: datetime | None, *, trigger: str, backfill_days: int | None,
                        max_records: int | None, chain: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    """Generic ``Unavailable → next provider``: each unavailable stream is retried on the fallback
    connections in order; a stream nobody could serve becomes a coverage gap (kind ``unavailable``)."""
    out: dict[str, dict[str, Any]] = {}
    for stream, exc in unavailable:
        tried: list[str] = []
        for fb in fallbacks_for(loaded):
            if fb in chain:
                continue
            tried.append(fb)
            try:
                res = await sync_connection(fb, trigger=f"fallback:{loaded.connection_id}", streams=[stream],
                                            backfill_days=backfill_days, max_records=max_records, _chain=chain)
            except ConnectorError as fexc:
                logger.info("fallback %s for %s/%s failed: %s", fb, loaded.connection_id, stream, fexc)
                continue
            if res.get("status") in ("succeeded", "partial") and not res.get("streams", {}).get(stream, {}).get(
                    "unavailable"):
                out[stream] = {"served_by": fb, "tried": tried, "new": res.get("new", 0)}
                break
        else:
            out[stream] = {"served_by": None, "tried": tried}
            await asyncio.to_thread(record_coverage_gap, loaded.connection_id, stream, exc, since, "unavailable")
    return out


async def replay_raw(connection_id: str, stream: str | None = None, limit: int = 10000) -> dict[str, int]:
    """Re-normalise stored raw payloads (after a normalize() fix) without refetching."""
    loaded = await asyncio.to_thread(load_connection, connection_id)
    connector = build_connector(loaded.connector_type, loaded.config, loaded.secrets, connection_id=connection_id)

    def _rows():
        db = SessionLocal()
        try:
            q = db.query(RawItem).filter(RawItem.connection_id == connection_id)
            if stream:
                q = q.filter(RawItem.stream == stream)
            return [
                (r.stream, RawRecord(stream=r.stream, external_id=r.external_id,
                                     payload=hydrate_payload(r.payload, r.blob_key), fetched_at=r.fetched_at))
                for r in q.order_by(RawItem.fetched_at).limit(limit)
            ]
        finally:
            db.close()

    rows = await asyncio.to_thread(_rows)
    totals = {"new": 0, "updated": 0, "unchanged": 0}
    try:
        by_stream: dict[str, list[tuple[RawRecord, list[Item]]]] = {}
        for s, record in rows:
            by_stream.setdefault(s, []).append((record, connector.normalize(record)))
        for s, normalized in by_stream.items():
            cursor = await asyncio.to_thread(_load_cursor, connection_id, s)
            counts = await asyncio.to_thread(
                _commit_batch,
                connection_id=connection_id,
                connector_type=loaded.connector_type,
                stream=s,
                batch=ChangeBatch(records=[], cursor=cursor),
                normalized=normalized,
                run_id="replay",
            )
            for k in totals:
                totals[k] += counts[k]
    finally:
        await _close(connector)
    return totals


def connection_health(row: Connection, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    quiet = False
    if row.quiet_after_hours and row.is_enabled:
        ref = row.last_item_at or row.created_at
        if ref is not None:
            ref = ref if ref.tzinfo else ref.replace(tzinfo=timezone.utc)
            quiet = now - ref > timedelta(hours=row.quiet_after_hours)
    return {
        "connection_id": row.connection_id,
        "status": row.status,
        "enabled": row.is_enabled,
        "last_sync_at": row.last_sync_at.isoformat() if row.last_sync_at else None,
        "last_success_at": row.last_success_at.isoformat() if row.last_success_at else None,
        "last_item_at": row.last_item_at.isoformat() if row.last_item_at else None,
        "consecutive_failures": row.consecutive_failures or 0,
        "quiet": quiet,
    }


def item_counts(connection_ids: list[str]) -> dict[str, int]:
    if not connection_ids:
        return {}
    db = SessionLocal()
    try:
        rows = (
            db.query(SourceItem.connection_id, func.count(SourceItem.item_id))
            .filter(SourceItem.connection_id.in_(connection_ids))
            .group_by(SourceItem.connection_id)
            .all()
        )
        return {cid: int(n) for cid, n in rows}
    finally:
        db.close()


__all__ = [
    "canonicalize_url",
    "check_config",
    "check_connection",
    "discover_connection",
    "replay_raw",
    "sync_connection",
    "stable_hash",
]
