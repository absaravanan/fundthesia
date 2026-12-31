"""Packs as configuration: versioned config objects + the audit log."""

from __future__ import annotations

from sqlalchemy import Column, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import WorkspaceKeyed, WorkspaceOwned
from infra.workspace import workspace_id

CONFIG_KINDS = (
    "pack", "entity_type", "entity", "source", "insight_type", "prompt", "skill", "rules",
    "exposure", "thesis", "preset", "block", "model_profile", "digest", "alert_rule",
    # agent specs live here too (M5); they follow the same lifecycle
    "agent",
)
STATUSES = ("draft", "shadow", "active", "retired")


class ConfigObject(WorkspaceOwned, Base):
    __tablename__ = "config_objects"

    id = Column(String, primary_key=True)
    pack = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    key = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    body = Column(JSONB, nullable=False)  # parsed body; markdown kinds keep {"front": {...}, "text": "..."}
    body_hash = Column(String, nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    status = Column(String, nullable=False, default="draft")
    parent_version = Column(Integer, nullable=True)
    author = Column(String, nullable=False, default="system")  # user:<id> | agent:<id> | seed
    change_note = Column(Text, nullable=False, default="")
    eval_result = Column(JSONB, nullable=True)
    approved_by = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)
    updated_at = TS(nullable=False, default=now)

    __table_args__ = (
        UniqueConstraint("workspace_id", "pack", "kind", "key", "version", name="uq_config_version"),
        Index("idx_config_active", "workspace_id", "pack", "kind", "status"),
    )


class AuditLog(WorkspaceKeyed, Base):
    __audit_visibility__ = True
    owner_id = Column(String, nullable=True, index=True)
    payload_version = Column(Integer, nullable=False, default=2)
    __table_args__ = (UniqueConstraint("workspace_id", "seq", name="uq_audit_workspace_seq"),)
    """Who did what (config change, publish, export, operation call). Hash-chained in M4."""

    __tablename__ = "audit_log"

    id = Column(String, primary_key=True)
    seq = Column(Integer, nullable=False)
    ts = TS(nullable=False, default=now, index=True)
    actor = Column(String, nullable=False)  # user:<id> | agent:<id>@<user> | system
    action = Column(String, nullable=False)  # operation name or config.* event
    surface = Column(String, nullable=False, default="internal")  # tool | route | mcp | internal
    target = Column(String, nullable=True)
    detail = Column(JSONB, nullable=False, default=dict)
    outcome = Column(String, nullable=False, default="ok")  # ok | denied | error | interrupted
    prev_hash = Column(String, nullable=False, default="")
    row_hash = Column(String, nullable=False, default="")


class PackRelease(WorkspaceOwned, Base):
    __tablename__ = "pack_releases"
    id = Column(String, primary_key=True)
    pack = Column(String, nullable=False, index=True)
    manifest_digest = Column(String, nullable=False)
    manifest = Column(JSONB, nullable=False)
    parent_id = Column(String, nullable=True)
    actor = Column(String, nullable=False)
    created_at = TS(nullable=False, default=now)
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_pack_release_workspace_id"),
        ForeignKeyConstraint(["workspace_id", "parent_id"], ["pack_releases.workspace_id", "pack_releases.id"], name="fk_pack_release_parent_workspace"),
    )


class PackHead(WorkspaceOwned, Base):
    __tablename__ = "pack_heads"
    pack = Column(String, primary_key=True)
    workspace_id = Column(String, ForeignKey("workspaces.id"), primary_key=True, default=workspace_id, index=True)
    release_id = Column(String, nullable=True)
    __table_args__ = (ForeignKeyConstraint(["workspace_id", "release_id"], ["pack_releases.workspace_id", "pack_releases.id"], name="fk_pack_head_release_workspace"),)


class OperationApproval(WorkspaceKeyed, Base):
    __private_actor_column__ = "principal_id"
    __tablename__ = "operation_approvals"
    id = Column(String, primary_key=True)
    principal_id = Column(String, nullable=False)
    operation = Column(String, nullable=False)
    binding_digest = Column(String, nullable=False)
    expires_at = TS(nullable=False)
    consumed_at = TS(nullable=True)
    created_at = TS(nullable=False, default=now)
