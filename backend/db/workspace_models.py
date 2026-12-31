"""Workspace identity and immutable, versioned application settings.

Domain objects are migrated separately. ``runtime_ready`` gates legacy APIs until
all their storage and execution paths support the workspace boundary.
"""
from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now


class Workspace(Base):
    __tablename__ = "workspaces"

    id = Column(String, primary_key=True)
    slug = Column(String, nullable=False, unique=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=False, default="")
    status = Column(String, nullable=False, default="active")
    created_by = Column(String, nullable=False)
    creation_key = Column(String, nullable=True)
    creation_hash = Column(String, nullable=True)
    active_revision = Column(Integer, nullable=False, default=1)
    runtime_ready = Column(Boolean, nullable=False, default=False)
    created_at = TS(nullable=False, default=now)
    updated_at = TS(nullable=False, default=now)
    __table_args__ = (CheckConstraint("status in ('active', 'archived')", name="ck_workspace_status"),
                      UniqueConstraint("created_by", "creation_key", name="uq_workspace_creation"))


class WorkspaceConfigRevision(Base):
    __tablename__ = "workspace_config_revisions"

    id = Column(String, primary_key=True)
    workspace_id = Column(String, ForeignKey("workspaces.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    based_on = Column(Integer, nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    body = Column(JSONB, nullable=False)
    body_hash = Column(String, nullable=False)
    created_by = Column(String, nullable=False)
    change_note = Column(Text, nullable=False, default="")
    created_at = TS(nullable=False, default=now)
    # Publication does not mutate the body. Rollback copies an old body to a new revision.
    activated_at = TS(nullable=True)
    activated_by = Column(String, nullable=True)
    __table_args__ = (UniqueConstraint("workspace_id", "version", name="uq_workspace_config_version"),)


class AgentThreadOwner(Base):
    """Owner binding for graph checkpoints, including legacy non-UI agent threads."""
    __tablename__ = "agent_thread_owners"

    thread_id = Column(String, primary_key=True)
    workspace_id = Column(String, ForeignKey("workspaces.id"), nullable=False, index=True)
    user_id = Column(String, nullable=False, index=True)  # also permits trusted system identities
    execution = Column(JSONB, nullable=True)  # verified settings/config pins for resumable turns
    created_at = TS(nullable=False, default=now)
