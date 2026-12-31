"""Knowledge library metadata; bytes live in the existing local/S3 blob store."""
from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, Integer, String, Text, UniqueConstraint

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceOwned


class KnowledgeItem(WorkspaceOwned, PrivateResource, Base):
    __tablename__ = "knowledge_items"
    id = Column(String, primary_key=True)
    kind = Column(String, nullable=False, index=True)  # document | wiki | file | quick_prompt
    title = Column(String, nullable=False)
    text = Column(Text, nullable=False, default="")
    blob_key = Column(String, nullable=True)
    filename = Column(String, nullable=True)
    content_type = Column(String, nullable=True)
    size = Column(Integer, nullable=True)
    created_by = Column(String, nullable=False)
    created_at = TS(nullable=False, default=now)
    updated_at = TS(nullable=False, default=now)
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_knowledge_workspace_id"),
        CheckConstraint("visibility in ('workspace', 'private') and (visibility <> 'private' or owner_id is not null)", name="ck_knowledge_visibility"),
    )


class DocumentChunk(WorkspaceOwned, Base):
    __tablename__ = "document_chunks"
    id = Column(String, primary_key=True)
    item_id = Column(String, nullable=False, index=True)
    ordinal = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)
    embedding = Column(Vector(384), nullable=False)
    model = Column(String, nullable=False)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "item_id"], ["knowledge_items.workspace_id", "knowledge_items.id"], ondelete="CASCADE", name="fk_chunk_parent_workspace"),)
