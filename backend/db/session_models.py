"""Session authentication, one-time login codes and workspace permission grants."""
from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash = Column(String, primary_key=True)
    user_id = Column(String, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    workspace_id = Column(String, ForeignKey("workspaces.id"), nullable=True)
    csrf_hash = Column(String, nullable=False)
    expires_at = TS(nullable=False)
    created_at = TS(nullable=False, default=now)
    revoked_at = TS(nullable=True)


class LoginCode(Base):
    __tablename__ = "login_codes"
    id = Column(String, primary_key=True)
    email = Column(String, nullable=False, index=True)
    code_hash = Column(String, nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    expires_at = TS(nullable=False)
    consumed_at = TS(nullable=True)
    created_at = TS(nullable=False, default=now)


class OAuthState(Base):
    __tablename__ = "oauth_states"
    state_hash = Column(String, primary_key=True)
    nonce = Column(String, nullable=False)
    expires_at = TS(nullable=False)


class WorkspaceMember(Base):
    __tablename__ = "workspace_members"
    id = Column(String, primary_key=True)
    workspace_id = Column(String, ForeignKey("workspaces.id"), nullable=False, default="frontier")
    user_id = Column(String, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String, nullable=False, default="viewer")
    read_only = Column(Boolean, nullable=False, default=False)
    audiences = Column(JSONB, nullable=True)  # null = all workspace audiences; [] = none
    permissions = Column(JSONB, nullable=False, default=list)
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", name="uq_workspace_member"),)
