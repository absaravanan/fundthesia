"""Connector protocol and metadata model.

A connector *type* is code (a ``SourceConnector`` subclass with a
``ConnectorSpec``). A *connection* is a configured instance stored in the
``connections`` table and edited from the UI. The lifecycle follows the
spec → check → discover → read pattern:

* ``spec``      JSON-Schema config form, category, auth, capabilities
* ``check``     can we connect with this config?
* ``discover``  catalog of streams / tables / tools with metadata
* ``list_changes`` incremental read: yields batches of raw records plus the
  cursor *after* that batch; the runtime commits records, then the cursor
* ``normalize`` raw record → ``Item`` rows

The shared runtime (``runtime.py``) owns raw capture, idempotent upserts,
watermarks, rate limits and the dead-letter queue, so connectors stay small.
"""

from __future__ import annotations

import enum
import hashlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, ClassVar

import httpx

# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------


class Category(str, enum.Enum):
    SOURCE = "source"  # feeds and public APIs ingested into items
    WEB = "web"  # crawling and page/board diffs
    DATABASE = "database"  # external databases: catalog + incremental reads
    MCP = "mcp"  # MCP servers: catalog of tools for agents


@dataclass(frozen=True)
class RateLimit:
    """A limit with an evidence tag.

    Tags: C confirmed (docs) / O observed / S secondary source /
    U unverified / A assumption.
    """

    requests: float
    per_seconds: float
    tag: str = "A"
    note: str = ""

    @property
    def rate(self) -> float:
        return self.requests / self.per_seconds


@dataclass(frozen=True)
class StreamSpec:
    name: str
    description: str = ""
    sync_mode: str = "incremental"  # incremental | full_refresh | snapshot_diff | tool
    cursor_field: str | None = None
    primary_key: tuple[str, ...] = ("external_id",)
    item_kind: str = "post"


@dataclass(frozen=True)
class ConnectorSpec:
    type: str
    name: str
    category: Category
    description: str
    config_schema: dict[str, Any]
    streams: tuple[StreamSpec, ...] = ()
    auth: str = "none"  # none | api_key | bearer | basic | oauth
    cursor: str = "timestamp"  # timestamp | etag | since_id | hash | snapshot | none
    default_cron: str | None = None
    rate_limit: RateLimit | None = None
    cost: str = "free"
    docs_url: str | None = None
    status: str = "stable"  # stable | beta | stretch
    supports_backfill: bool = False
    icon: str | None = None

    def secret_fields(self) -> list[str]:
        props = (self.config_schema or {}).get("properties", {})
        return [k for k, v in props.items() if isinstance(v, dict) and v.get("secret")]

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "name": self.name,
            "category": self.category.value,
            "description": self.description,
            "config_schema": self.config_schema,
            "streams": [
                {
                    "name": s.name,
                    "description": s.description,
                    "sync_mode": s.sync_mode,
                    "cursor_field": s.cursor_field,
                    "primary_key": list(s.primary_key),
                    "item_kind": s.item_kind,
                }
                for s in self.streams
            ],
            "auth": self.auth,
            "cursor": self.cursor,
            "default_cron": self.default_cron,
            "rate_limit": (
                {
                    "requests": self.rate_limit.requests,
                    "per_seconds": self.rate_limit.per_seconds,
                    "tag": self.rate_limit.tag,
                    "note": self.rate_limit.note,
                }
                if self.rate_limit
                else None
            ),
            "cost": self.cost,
            "docs_url": self.docs_url,
            "status": self.status,
            "supports_backfill": self.supports_backfill,
            "secret_fields": self.secret_fields(),
            "icon": self.icon,
        }


# ---------------------------------------------------------------------------
# Records and items
# ---------------------------------------------------------------------------


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def stable_hash(value: Any) -> str:
    if isinstance(value, (bytes, bytearray)):
        data = bytes(value)
    elif isinstance(value, str):
        data = value.encode("utf-8")
    else:
        data = json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


@dataclass
class RawRecord:
    stream: str
    external_id: str
    payload: dict[str, Any]
    fetched_at: datetime = field(default_factory=utcnow)

    @property
    def content_hash(self) -> str:
        return stable_hash(self.payload)


@dataclass
class Item:
    kind: str
    external_id: str
    title: str | None = None
    url: str | None = None
    text: str | None = None
    authors: list[str] = field(default_factory=list)
    published_at: datetime | None = None
    meta: dict[str, Any] = field(default_factory=dict)
    # Normally inherited from the raw record; set to emit several items per record.
    stream: str | None = None

    def content_hash(self) -> str:
        return stable_hash(
            {
                "kind": self.kind,
                "title": self.title,
                "url": self.url,
                "text": self.text,
                "authors": self.authors,
                "published_at": self.published_at.isoformat() if self.published_at else None,
                "meta": self.meta,
            }
        )


@dataclass
class Snapshot:
    """Latest state of a page / board / document, kept for diffing."""

    key: str
    content: Any
    stream: str | None = None

    @property
    def content_hash(self) -> str:
        return stable_hash(self.content)


@dataclass
class ChangeBatch:
    """Records from one page/request plus the cursor valid *after* committing them.

    ``snapshots`` are written in the same transaction as ``records``, so a
    diff connector never loses a change if the run dies halfway.
    """

    records: list[RawRecord]
    cursor: dict[str, Any]
    snapshots: list[Snapshot] = field(default_factory=list)
    # Optional per-stream run stats (cumulative for the stream so far); the runtime merges
    # them into ``connector_runs.stats.streams[stream]``. Not persisted in the cursor.
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass
class WindowCoverage:
    """Did a "what is listed now" read reach back to an explicit ``since``?

    Connectors that read one (or a few) pages per subject (feed, handle, repo,
    author) use it to drop records older than ``since`` and to flag subjects
    whose read was full and still newer than ``since``: the requested window
    was not covered, so silence there is not evidence of absence.
    ``stats()`` is empty when no ``since`` was given (normal incremental runs).
    """

    since: datetime | None
    covered: bool = True
    oldest_seen_at: datetime | None = None
    uncovered: list[str] = field(default_factory=list)
    dropped_before_since: int = 0

    def in_window(self, when: datetime | None) -> bool:
        """False (and counted) when ``when`` is older than ``since``; undated records are kept."""
        if self.since is None or when is None or when >= self.since:
            return True
        self.dropped_before_since += 1
        return False

    def mark_uncovered(self, subject: str) -> None:
        if self.since is None:
            return
        self.covered = False
        if subject not in self.uncovered:
            self.uncovered.append(subject)

    def observe(self, subject: str, times: Any, *, more: bool) -> bool:
        """Record what one subject's read saw. ``more``: the source holds older entries we did
        not read (a full page, a next cursor, a truncated feed). Returns True when covered."""
        seen = [t for t in times if t is not None]
        oldest = min(seen) if seen else None
        if oldest is not None and (self.oldest_seen_at is None or oldest < self.oldest_seen_at):
            self.oldest_seen_at = oldest
        if self.since is None:
            return True
        if not more or (oldest is not None and oldest <= self.since):
            return True
        self.mark_uncovered(subject)
        return False

    def stats(self) -> dict[str, Any]:
        if self.since is None:
            return {}
        return {
            "window_since": self.since.isoformat(),
            "window_covered": self.covered,
            "oldest_seen_at": self.oldest_seen_at.isoformat() if self.oldest_seen_at else None,
            "window_uncovered": self.uncovered[:50],
            "dropped_before_since": self.dropped_before_since,
        }


class SnapshotReader:
    """Read access to previous snapshots (the runtime provides a DB-backed one)."""

    async def get(self, stream: str, key: str) -> Any | None:  # pragma: no cover - interface
        raise NotImplementedError


class MemorySnapshots(SnapshotReader):
    """In-memory snapshots, for tests and dry runs."""

    def __init__(self) -> None:
        self.data: dict[tuple[str, str], Any] = {}

    async def get(self, stream: str, key: str) -> Any | None:
        return self.data.get((stream, key))

    def apply(self, stream: str, batch: ChangeBatch) -> None:
        for snap in batch.snapshots:
            self.data[(snap.stream or stream, snap.key)] = snap.content


@dataclass
class CheckResult:
    ok: bool
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class DiscoveredStream:
    name: str
    description: str = ""
    sync_mode: str = "incremental"
    cursor_field: str | None = None
    primary_key: list[str] | None = None
    json_schema: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ErrorClass(str, enum.Enum):
    RETRYABLE = "retryable"  # network blips, 5xx
    RATE_LIMITED = "rate_limited"  # 429 / quota
    AUTH = "auth"  # 401/403: needs a human
    NOT_FOUND = "not_found"  # 404/410: skip the record
    INVALID = "invalid"  # bad payload: dead-letter the record
    PERMANENT = "permanent"


class ConnectorError(Exception):
    def __init__(self, message: str, error_class: ErrorClass = ErrorClass.PERMANENT, *, retry_after: float | None = None):
        super().__init__(message)
        self.error_class = error_class
        self.retry_after = retry_after


class Unavailable(ConnectorError):
    """The provider is down or refused: try the next provider in the chain (typed fall-through)."""

    def __init__(self, message: str, *, retry_after: float | None = None, status_code: int | None = None):
        super().__init__(message, ErrorClass.RETRYABLE, retry_after=retry_after)
        self.status_code = status_code


class NotConfigured(ConnectorError):
    """A key or setting is missing: skip quietly (not an error, not a gap). Classed ``AUTH`` so a
    direct caller (check, a provider chain) still sees that a human must supply credentials."""

    def __init__(self, message: str, *, field: str | None = None):
        super().__init__(message, ErrorClass.AUTH)
        self.field = field


class NoData(ConnectorError):
    """The source has nothing for this window/subject. Recorded as a coverage gap:
    "source X unavailable for a..b; not evidence of absence"."""

    def __init__(self, message: str, *, subject: str | None = None, window: tuple[Any, Any] | None = None):
        super().__init__(message, ErrorClass.NOT_FOUND)
        self.subject = subject
        self.window = window


class BudgetExceeded(ConnectorError):
    """A paid source hit its configured cap; the sync stops cleanly."""

    def __init__(self, message: str):
        super().__init__(message, ErrorClass.RATE_LIMITED)


def classify_http_error(exc: BaseException) -> ErrorClass:
    if isinstance(exc, ConnectorError):
        return exc.error_class
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 429:
            return ErrorClass.RATE_LIMITED
        if code in (401, 403):
            return ErrorClass.AUTH
        if code in (404, 410):
            return ErrorClass.NOT_FOUND
        if code >= 500:
            return ErrorClass.RETRYABLE
        return ErrorClass.PERMANENT
    if isinstance(exc, (httpx.TransportError, TimeoutError)):
        return ErrorClass.RETRYABLE
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return ErrorClass.INVALID
    return ErrorClass.PERMANENT


# ---------------------------------------------------------------------------
# Context and base class
# ---------------------------------------------------------------------------


@dataclass
class ConnectorContext:
    connection_id: str
    http: Any  # infra.connectors.http.ConnectorHttp
    snapshots: Any = None  # infra.connectors.runtime.SnapshotStore (diff connectors)
    now: datetime = field(default_factory=utcnow)
    backfill_days: int | None = None
    max_records: int | None = None
    logger: Any = None
    # Collection interval, not the observation clock. Keep ``now`` at actual fetch time.
    window_start: datetime | None = None
    window_end: datetime | None = None
    historical_scope: str | None = None


class SourceConnector:
    """Base class. Subclasses set ``spec`` and implement the read path."""

    spec: ClassVar[ConnectorSpec]

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], ctx: ConnectorContext):
        self.config = config or {}
        self.secrets = secrets or {}
        self.ctx = ctx

    # -- metadata ---------------------------------------------------------
    @classmethod
    def capabilities(cls) -> dict[str, Any]:
        return cls.spec.to_dict()

    # -- lifecycle --------------------------------------------------------
    async def check(self) -> CheckResult:
        """Default: try to read one batch of the first stream."""
        stream = self.spec.streams[0].name if self.spec.streams else None
        if stream is None:
            return CheckResult(ok=True, message="No streams to check")
        async for batch in self.list_changes(stream, since=None, cursor={}):
            return CheckResult(ok=True, message=f"Read {len(batch.records)} record(s)")
        return CheckResult(ok=True, message="Connected, no records")

    async def discover(self) -> list[DiscoveredStream]:
        return [
            DiscoveredStream(
                name=s.name,
                description=s.description,
                sync_mode=s.sync_mode,
                cursor_field=s.cursor_field,
                primary_key=list(s.primary_key),
                metadata={"item_kind": s.item_kind},
            )
            for s in self.spec.streams
        ]

    def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        raise NotImplementedError

    async def fetch(self, stream: str, ids: list[str]) -> list[RawRecord]:
        raise NotImplementedError(f"{self.spec.type} does not support fetch by id")

    def normalize(self, record: RawRecord) -> list[Item]:
        raise NotImplementedError

    def classify_error(self, exc: BaseException) -> ErrorClass:
        return classify_http_error(exc)

    async def aclose(self) -> None:
        return None

    # -- typed outcomes ----------------------------------------------------
    def require_secret(self, name: str, label: str | None = None) -> str:
        """The secret's value, or ``NotConfigured`` (the runtime skips the stream quietly)."""
        value = str(self.secrets.get(name) or "").strip()
        if not value:
            raise NotConfigured(f"{label or self.spec.name} {name} is not set", field=name)
        return value

    def no_data(self, stream: str, *, since: datetime | None, subject: str | None = None) -> NoData:
        """Build the ``NoData`` outcome for an explicit window that returned nothing."""
        return NoData(f"{self.spec.type}/{stream}: no records for the requested window"
                      + (f" ({subject})" if subject else ""), subject=subject, window=(since, self.ctx.now))


def parse_datetime(value: Any) -> datetime | None:
    """Best-effort ISO / RFC-2822 / epoch parser that always returns aware UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    text = str(value).strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        pass
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%d%H%M%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.replace("\n", ",").split(",") if v.strip()]
    return list(value)
