"""Private research drafts and public attribution, kept separate from chat history."""
from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKeyConstraint, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceOwned


class InsightDraft(WorkspaceOwned, PrivateResource, Base):
    __tablename__ = "insight_drafts"
    __reviewable__ = True

    id = Column(String, primary_key=True)
    visibility = Column(String, nullable=False, default="private")
    owner_id = Column(String, nullable=False, index=True)
    version = Column(Integer, nullable=False, default=1)
    status = Column(String, nullable=False, default="draft")  # draft | submitted | published
    claim = Column(Text, nullable=False)
    summary = Column(Text, nullable=False, default="")
    insight_type = Column(String, nullable=False, default="research")
    entities = Column(JSONB, nullable=False, default=list)
    evidence_ids = Column(JSONB, nullable=False, default=list)
    # Restricted provenance; never copied onto the shared insight or public audit.
    origin_conversation_id = Column(String, nullable=True)
    origin_message_id = Column(String, nullable=True)
    verification = Column(JSONB, nullable=True)
    evidence_snapshot = Column(JSONB, nullable=False, default=list)
    verified_payload_hash = Column(String, nullable=True)
    config_revision = Column(Integer, nullable=True)
    supersedes_id = Column(String, nullable=True)
    expected_insight_revision = Column(Integer, nullable=True)
    published_insight_id = Column(String, nullable=True)
    publication_key = Column(String, nullable=True)
    allow_evidence_sharing = Column(Boolean, nullable=False, default=False)
    reviewed_by = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)
    updated_at = TS(nullable=False, default=now)
    __table_args__ = (
        CheckConstraint("visibility = 'private' and owner_id is not null", name="ck_insight_draft_private"),
        CheckConstraint("status in ('draft', 'submitted', 'published')", name="ck_insight_draft_status"),
        UniqueConstraint("workspace_id", "owner_id", "publication_key", name="uq_insight_draft_publication_key"),
        ForeignKeyConstraint(["workspace_id", "published_insight_id"], ["insights.workspace_id", "insights.id"], name="fk_draft_published_workspace"),
        ForeignKeyConstraint(["workspace_id", "supersedes_id"], ["insights.workspace_id", "insights.id"], name="fk_draft_supersedes_workspace"),
    )


class InsightPublisher(WorkspaceOwned, Base):
    __tablename__ = "insight_publishers"

    insight_id = Column(String, primary_key=True)
    user_id = Column(String, nullable=False)
    reviewed_by = Column(String, nullable=True)
    origin_type = Column(String, nullable=False, default="user")
    config_revision = Column(Integer, nullable=False)
    created_at = TS(nullable=False, default=now)
    __table_args__ = (ForeignKeyConstraint(["workspace_id", "insight_id"], ["insights.workspace_id", "insights.id"], name="fk_publisher_insight_workspace"),)
