"""Platform tables: scheduler v2, job runtime, connector framework.

Generic (not tied to any domain package). Everything here is created by
Alembic revision ``0002_platform``; ``Base.metadata`` stays the single
source of truth for autogenerate.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    TIMESTAMP,
    BigInteger,
    Boolean,
    Column,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceOwned
from infra.workspace import workspace_id as current_workspace_id


def _now() -> datetime:
    return datetime.utcnow()


# ---------------------------------------------------------------------------
# P1 Scheduler v2
# ---------------------------------------------------------------------------


class Schedule(WorkspaceKeyed, Base):
    """A cron schedule that fires a pipeline, an agent or a connector sync."""

    __tablename__ = "schedules"

    schedule_id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    slug = Column(String, nullable=False)
    description = Column(Text, nullable=False, default="", server_default="")
    cron = Column(String, nullable=False)
    timezone = Column(String, nullable=False, default="UTC", server_default="UTC")
    # pipeline | agent | connector
    target_kind = Column(String, nullable=False)
    # pipeline: registered pipeline name; agent: agent_id; connector: connection_id
    target = Column(String, nullable=False)
    # pipeline kwargs / agent {prompt_template} / connector {streams, mode}
    target_args = Column(JSONB, nullable=False, default=dict, server_default="{}")
    tool_allowlist = Column(JSONB, nullable=True)
    mcp_allowlist = Column(JSONB, nullable=True)
    # skip | once | all
    catchup = Column(String, nullable=False, default="once", server_default="once")
    max_concurrency = Column(Integer, nullable=False, default=1, server_default="1")
    timeout_s = Column(Integer, nullable=False, default=900, server_default="900")
    retry_max = Column(Integer, nullable=False, default=3, server_default="3")
    retry_backoff_s = Column(Integer, nullable=False, default=30, server_default="30")
    # fresh | continue
    context_mode = Column(String, nullable=False, default="fresh", server_default="fresh")
    notify = Column(JSONB, nullable=False, default=dict, server_default="{}")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true", index=True)
    next_run_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    last_fire_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_run_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_success_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_status = Column(String, nullable=True)
    consecutive_failures = Column(Integer, nullable=False, default=0, server_default="0")
    owner_user_id = Column(String, nullable=True, index=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    updated_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now, onupdate=_now)
    meta = Column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (Index("idx_schedules_due", "is_active", "next_run_at"), Index("ix_schedules_slug", "workspace_id", "slug", unique=True))


class ScheduleRun(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __tablename__ = "schedule_runs"

    run_id = Column(String, primary_key=True)
    schedule_id = Column(
        String, nullable=False, index=True
    )
    # cron | catchup | manual
    trigger = Column(String, nullable=False, default="cron", server_default="cron")
    scheduled_for = Column(TIMESTAMP(timezone=True), nullable=False)
    # queued | running | succeeded | failed | retrying | dead | skipped | cancelled
    status = Column(String, nullable=False, default="queued", server_default="queued", index=True)
    attempt = Column(Integer, nullable=False, default=0, server_default="0")
    job_id = Column(BigInteger, nullable=True)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    finished_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    tokens_in = Column(Integer, nullable=True)
    tokens_out = Column(Integer, nullable=True)
    cost_usd = Column(Float, nullable=True)
    trace = Column(JSONB, nullable=False, default=list, server_default="[]")
    artifacts = Column(JSONB, nullable=False, default=list, server_default="[]")
    result = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
    workflow_run_id = Column(String, nullable=True, index=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)

    __table_args__ = (
        UniqueConstraint("workspace_id", "schedule_id", "scheduled_for", "trigger", name="uq_schedule_runs_fire"),
        ForeignKeyConstraint(["workspace_id", "schedule_id"], ["schedules.workspace_id", "schedules.schedule_id"], ondelete="CASCADE", name="fk_schedule_run_workspace"),
        Index("idx_schedule_runs_lookup", "schedule_id", "created_at"),
    )


# ---------------------------------------------------------------------------
# P2 Job runtime
# ---------------------------------------------------------------------------


class DeadLetter(PrivateResource, WorkspaceKeyed, Base):
    __private_execution__ = True
    """Anything that failed permanently: a job, a connector record, a sync."""

    __tablename__ = "dead_letters"

    dead_letter_id = Column(String, primary_key=True)
    # job | connector_record | connector_sync
    source_kind = Column(String, nullable=False, index=True)
    # task name or connection_id
    source_ref = Column(String, nullable=False, index=True)
    stream = Column(String, nullable=True)
    external_id = Column(String, nullable=True)
    payload = Column(JSONB, nullable=False, default=dict, server_default="{}")
    error_class = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    attempts = Column(Integer, nullable=False, default=1, server_default="1")
    # open | retried | resolved | discarded
    status = Column(String, nullable=False, default="open", server_default="open", index=True)
    first_failed_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    last_failed_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    resolved_at = Column(TIMESTAMP(timezone=True), nullable=True)


class JobIdempotency(PrivateResource, WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __private_execution__ = True
    """Completed idempotency keys: a job with a known key is not run twice."""

    __tablename__ = "job_idempotency"

    key = Column(String, primary_key=True)
    task_name = Column(String, nullable=False)
    result = Column(JSONB, nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)


class PlatformAlert(WorkspaceKeyed, Base):
    """Watchdog findings: a quiet source, a schedule failing N times, ..."""

    __tablename__ = "platform_alerts"

    alert_id = Column(String, primary_key=True)
    # source_quiet | schedule_failing | connection_failing
    kind = Column(String, nullable=False, index=True)
    ref = Column(String, nullable=False, index=True)
    severity = Column(String, nullable=False, default="warning", server_default="warning")
    message = Column(Text, nullable=False)
    details = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    resolved_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)


# ---------------------------------------------------------------------------
# P3 Connector framework (sources, databases, MCP servers)
# ---------------------------------------------------------------------------


class Connection(WorkspaceOwned, Base):
    """A configured instance of a connector type (an RSS set, a Postgres DB, an MCP server)."""

    __tablename__ = "connections"

    connection_id = Column(String, primary_key=True)
    connector_type = Column(String, nullable=False, index=True)
    # source | web | api | database | mcp
    category = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    slug = Column(String, nullable=False, index=True)
    description = Column(Text, nullable=False, default="", server_default="")
    config = Column(JSONB, nullable=False, default=dict, server_default="{}")
    # Fernet-encrypted secret values keyed by config field name.
    secrets = Column(JSONB, nullable=False, default=dict, server_default="{}")
    is_enabled = Column(Boolean, nullable=False, default=True, server_default="true", index=True)
    # untested | healthy | degraded | failing
    status = Column(String, nullable=False, default="untested", server_default="untested")
    last_check_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_check_ok = Column(Boolean, nullable=True)
    last_check_message = Column(Text, nullable=True)
    last_sync_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_success_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_item_at = Column(TIMESTAMP(timezone=True), nullable=True)
    consecutive_failures = Column(Integer, nullable=False, default=0, server_default="0")
    # Watchdog: alert when no new item for this many hours (null = never).
    quiet_after_hours = Column(Integer, nullable=True)
    tags = Column(JSONB, nullable=False, default=list, server_default="[]")
    owner_user_id = Column(String, nullable=True, index=True)
    workspace_id = Column(String, ForeignKey("workspaces.id"), nullable=False, default=current_workspace_id, index=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    updated_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now, onupdate=_now)
    meta = Column(JSONB, nullable=False, default=dict, server_default="{}")
    __table_args__ = (UniqueConstraint("workspace_id", "slug", name="uq_connection_workspace_slug"), UniqueConstraint("workspace_id", "connection_id", name="uq_connection_workspace_id"))


class ConnectionStream(WorkspaceOwned, Base):
    """Catalog entry: one stream / table / MCP tool exposed by a connection."""

    __tablename__ = "connection_streams"

    connection_id = Column(
        String, primary_key=True
    )
    stream = Column(String, primary_key=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    # incremental | full_refresh | snapshot_diff | tool
    sync_mode = Column(String, nullable=False, default="incremental", server_default="incremental")
    cursor_field = Column(String, nullable=True)
    primary_key = Column(JSONB, nullable=True)
    json_schema = Column(JSONB, nullable=True)
    # Free-form catalog metadata: columns, row estimates, tool input schema, ...
    metadata_ = Column("metadata", JSONB, nullable=False, default=dict, server_default="{}")
    description = Column(Text, nullable=True)
    discovered_at = Column(TIMESTAMP(timezone=True), nullable=True)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "connection_id"], ["connections.workspace_id", "connections.connection_id"], ondelete="CASCADE", name="fk_connection_streams_connection_workspace"),)


class SourceCursor(WorkspaceOwned, Base):
    __workspace_bulk__ = True
    """Per-stream watermark. Advanced only after the records are committed."""

    __tablename__ = "source_cursors"

    connection_id = Column(
        String, primary_key=True
    )
    stream = Column(String, primary_key=True)
    cursor = Column(JSONB, nullable=False, default=dict, server_default="{}")
    watermark_at = Column(TIMESTAMP(timezone=True), nullable=True)
    updated_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now, onupdate=_now)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "connection_id"], ["connections.workspace_id", "connections.connection_id"], ondelete="CASCADE", name="fk_source_cursors_connection_workspace"),)


class ConnectorRun(WorkspaceOwned, Base):
    __tablename__ = "connector_runs"

    run_id = Column(String, primary_key=True)
    connection_id = Column(
        String, nullable=False, index=True
    )
    # manual | schedule | backfill
    trigger = Column(String, nullable=False, default="manual", server_default="manual")
    schedule_run_id = Column(String, nullable=True)
    # running | succeeded | partial | failed
    status = Column(String, nullable=False, default="running", server_default="running", index=True)
    started_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    finished_at = Column(TIMESTAMP(timezone=True), nullable=True)
    stats = Column(JSONB, nullable=False, default=dict, server_default="{}")
    error = Column(Text, nullable=True)

    __table_args__ = (*(Index("idx_connector_runs_lookup", "connection_id", "started_at"),), ForeignKeyConstraint(["workspace_id", "connection_id"], ["connections.workspace_id", "connections.connection_id"], ondelete="CASCADE", name="fk_connector_runs_connection_workspace"))


class RawItem(WorkspaceOwned, Base):
    __workspace_bulk__ = True
    """Raw payload captured before parsing (replayable)."""

    __tablename__ = "raw_items"

    raw_id = Column(String, primary_key=True)
    connection_id = Column(
        String, nullable=False
    )
    stream = Column(String, nullable=False)
    external_id = Column(String, nullable=False)
    content_hash = Column(String, nullable=False)
    payload = Column(JSONB, nullable=False)
    fetched_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    run_id = Column(String, nullable=True)
    # raw bytes (large HTML/PDF/text fields) live in object storage keyed by content hash
    blob_key = Column(String, nullable=True)

    __table_args__ = (*(
        UniqueConstraint(
            "connection_id", "stream", "external_id", "content_hash", name="uq_raw_items_version"
        ),
        Index("idx_raw_items_lookup", "connection_id", "stream", "fetched_at"),
    ), ForeignKeyConstraint(["workspace_id", "connection_id"], ["connections.workspace_id", "connections.connection_id"], ondelete="CASCADE", name="fk_raw_items_connection_workspace"))


class SourceItem(WorkspaceOwned, Base):
    __workspace_bulk__ = True
    """Normalised item, upserted idempotently on (connection, stream, external_id)."""

    __tablename__ = "items"

    item_id = Column(String, primary_key=True)
    connection_id = Column(
        String, nullable=False
    )
    connector_type = Column(String, nullable=False, index=True)
    stream = Column(String, nullable=False)
    external_id = Column(String, nullable=False)
    # post | article | paper | release | repo | filing | job_posted | job_removed |
    # page_change | tweet | model | dataset | news | video | record
    kind = Column(String, nullable=False, index=True)
    url = Column(Text, nullable=True)
    canonical_url = Column(Text, nullable=True, index=True)
    title = Column(Text, nullable=True)
    text = Column(Text, nullable=True)
    authors = Column(JSONB, nullable=False, default=list, server_default="[]")
    published_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    fetched_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    # three timestamps (HARNESS §3.1): published_at (source claims), first_seen_at (we fetched it),
    # available_at (earliest a replay may see it; filings use the filed time; NULL = undated → no replay)
    first_seen_at = Column(TIMESTAMP(timezone=True), nullable=True)
    available_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)
    # standard model per data family (PriceBar, Filing, NewsItem, Paper, Repo, JobPosting, ...)
    std_kind = Column(String, nullable=True, index=True)
    std = Column(JSONB, nullable=True)
    entities = Column(JSONB, nullable=False, default=list, server_default="[]")  # resolved node ids
    updated_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    content_hash = Column(String, nullable=False)
    version = Column(Integer, nullable=False, default=1, server_default="1")
    raw_id = Column(String, nullable=True)
    meta = Column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (*(
        UniqueConstraint("connection_id", "stream", "external_id", name="uq_items_identity"),
        Index("idx_items_recent", "connection_id", "published_at"),
    ), ForeignKeyConstraint(["workspace_id", "connection_id"], ["connections.workspace_id", "connections.connection_id"], ondelete="CASCADE", name="fk_items_connection_workspace"), UniqueConstraint("workspace_id", "item_id", name="uq_source_item_workspace_id"))


class SourceSnapshot(WorkspaceOwned, Base):
    """Latest snapshot of a page / job board / JSON document, used for diffs."""

    __tablename__ = "source_snapshots"

    connection_id = Column(
        String, primary_key=True
    )
    stream = Column(String, primary_key=True)
    key = Column(String, primary_key=True)
    content_hash = Column(String, nullable=False)
    content = Column(JSONB, nullable=False)
    captured_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    previous_hash = Column(String, nullable=True)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "connection_id"], ["connections.workspace_id", "connections.connection_id"], ondelete="CASCADE", name="fk_source_snapshots_connection_workspace"),)


# ---------------------------------------------------------------------------
# P6 Notifications (the Inbox)
# ---------------------------------------------------------------------------


class Notification(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __targeted_user__ = True
    """Something an agent, schedule, pipeline or the platform wants a person to see.

    ``user_id`` targets one person; NULL broadcasts to everyone allowed to see
    ``audience`` (NULL audience = all users). Per-user read/archive state lives
    in ``notification_receipts`` so broadcasts work.
    """

    __tablename__ = "notifications"

    notification_id = Column(String, primary_key=True)
    # message | insight | alert | digest | report | failure
    kind = Column(String, nullable=False, default="message", server_default="message", index=True)
    # info | success | warning | critical
    severity = Column(String, nullable=False, default="info", server_default="info")
    title = Column(Text, nullable=False)
    body = Column(Text, nullable=False, default="", server_default="")  # markdown
    # Structured payload rendered by the Inbox: metrics, links, items, table.
    data = Column(JSONB, nullable=False, default=dict, server_default="{}")
    # agent | schedule | pipeline | connector | system | user
    source_kind = Column(String, nullable=False, default="system", server_default="system", index=True)
    source_ref = Column(String, nullable=True, index=True)
    source_name = Column(String, nullable=True)
    agent_id = Column(String, nullable=True, index=True)
    schedule_id = Column(String, nullable=True, index=True)
    run_id = Column(String, nullable=True)
    conversation_id = Column(String, nullable=True)
    user_id = Column(String, nullable=True, index=True)
    audience = Column(String, nullable=True, index=True)  # e.g. "admins", "pm", "ai_team"
    dedupe_key = Column(String, nullable=True)
    channels = Column(JSONB, nullable=False, default=dict, server_default="{}")  # delivery status per channel
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now, index=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)

    __table_args__ = (Index("idx_notifications_feed", "user_id", "audience", "created_at"), UniqueConstraint("workspace_id", "dedupe_key", name="uq_notification_workspace_dedupe"))


class NotificationReceipt(WorkspaceKeyed, Base):
    __table_args__ = (ForeignKeyConstraint(["workspace_id", "notification_id"], ["notifications.workspace_id", "notifications.notification_id"], ondelete="CASCADE", name="fk_receipt_notification_workspace"),)
    __workspace_bulk__ = True
    __private_actor_column__ = "user_id"
    __tablename__ = "notification_receipts"

    notification_id = Column(
        String, primary_key=True
    )
    user_id = Column(String, primary_key=True)
    read_at = Column(TIMESTAMP(timezone=True), nullable=True)
    archived_at = Column(TIMESTAMP(timezone=True), nullable=True)
    pinned = Column(Boolean, nullable=False, default=False, server_default="false")


class RepairRequest(WorkspaceKeyed, Base):
    """A broken / redirected / silent channel waiting for repair (outbox ``channel_broken``).
    The register agent (rediscover) or the ``repair`` block mode picks open rows up; ops sees them."""

    __tablename__ = "repair_requests"

    request_id = Column(String, primary_key=True)
    kind = Column(String, nullable=False, default="channel")  # channel | connection | source
    ref = Column(String, nullable=False, index=True)  # channel id / connection id
    connection_id = Column(String, nullable=True)
    reason = Column(Text, nullable=False)
    details = Column(JSONB, nullable=False, default=dict, server_default="{}")
    status = Column(String, nullable=False, default="open", server_default="open", index=True)  # open | in_progress | done | dismissed
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    resolved_at = Column(TIMESTAMP(timezone=True), nullable=True)


__all__ = [
    "Notification",
    "NotificationReceipt",
    "Connection",
    "ConnectionStream",
    "ConnectorRun",
    "DeadLetter",
    "JobIdempotency",
    "PlatformAlert",
    "RawItem",
    "RepairRequest",
    "Schedule",
    "ScheduleRun",
    "SourceCursor",
    "SourceItem",
    "SourceSnapshot",
]
