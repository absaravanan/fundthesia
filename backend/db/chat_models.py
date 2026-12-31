"""Persistent app conversations; separate from agent checkpoints and task inbox messages."""
from sqlalchemy import Column, ForeignKey, ForeignKeyConstraint, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import WorkspaceOwned
from infra.workspace import workspace_id


class Conversation(WorkspaceOwned, Base):
    __private_actor_column__ = "user_id"
    __table_args__ = (UniqueConstraint("workspace_id", "id", name="uq_conversation_workspace_id"),)
    __tablename__ = "conversations"
    id = Column(String, primary_key=True)
    workspace_id = Column(String, ForeignKey("workspaces.id"), nullable=False, default=workspace_id, index=True)
    user_id = Column(String, ForeignKey("users.user_id"), nullable=False, index=True)
    title = Column(String, nullable=False, default="New chat")
    agent_id = Column(String, nullable=False, default="orchestrator")
    audience = Column(String, nullable=False, default="investment")
    as_of = TS(nullable=True)
    created_at = TS(nullable=False, default=now)
    updated_at = TS(nullable=False, default=now, index=True)
    archived_at = TS(nullable=True)


class ChatMessage(WorkspaceOwned, Base):
    __private_chat_child__ = True
    __table_args__ = (ForeignKeyConstraint(["workspace_id", "conversation_id"], ["conversations.workspace_id", "conversations.id"], ondelete="CASCADE", name="fk_message_conversation_workspace"),)
    __tablename__ = "chat_messages"
    id = Column(String, primary_key=True)
    conversation_id = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False, default="")
    result = Column(JSONB, nullable=False, default=dict)
    feedback = Column(JSONB, nullable=True)
    created_at = TS(nullable=False, default=now)


class ChatTurn(WorkspaceOwned, Base):
    __private_chat_child__ = True
    __tablename__ = "chat_turns"
    id = Column(String, primary_key=True)
    conversation_id = Column(String, nullable=False, index=True)
    request_id = Column(String, nullable=False)
    status = Column(String, nullable=False, default="running")
    created_at = TS(nullable=False, default=now)
    ended_at = TS(nullable=True)
    __table_args__ = (UniqueConstraint("workspace_id", "conversation_id", "request_id", name="uq_chat_request"), UniqueConstraint("workspace_id", "id", name="uq_chat_turn_workspace_id"), ForeignKeyConstraint(["workspace_id", "conversation_id"], ["conversations.workspace_id", "conversations.id"], ondelete="CASCADE", name="fk_turn_conversation_workspace"))


class ChatEvent(WorkspaceOwned, Base):
    __private_chat_child__ = True
    __table_args__ = (ForeignKeyConstraint(["workspace_id", "turn_id"], ["chat_turns.workspace_id", "chat_turns.id"], ondelete="CASCADE", name="fk_event_turn_workspace"),)
    __tablename__ = "chat_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    turn_id = Column(String, nullable=False, index=True)
    event = Column(String, nullable=False)
    data = Column(JSONB, nullable=False, default=dict)
    created_at = TS(nullable=False, default=now)
