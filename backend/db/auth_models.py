"""Minimal auth (M0): users, roles, audiences, API tokens.

Roles are ordered: viewer < analyst < operator < admin. The policy layer (M5)
checks the role of the acting user; an agent acting for a user inherits it.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Column, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import WorkspaceKeyed

ROLES = ("viewer", "analyst", "operator", "admin")


class User(Base):
    __tablename__ = "users"

    user_id = Column(String, primary_key=True)
    email = Column(String, nullable=False, unique=True)
    name = Column(String, nullable=False, default="")
    role = Column(String, nullable=False, default="viewer")
    # audiences this user receives: investment | ai_team | ops | preview
    audiences = Column(JSONB, nullable=False, default=list, server_default="[]")
    # reviewer mode (M9): read-only and daily caps, whatever the role says
    read_only = Column(Boolean, nullable=False, default=False, server_default="false")
    prefs = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = TS(nullable=False, default=now)


class ApiToken(Base):
    __tablename__ = "api_tokens"

    token_hash = Column(String, primary_key=True)
    user_id = Column(String, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    label = Column(String, nullable=False, default="")
    created_at = TS(nullable=False, default=now)
    revoked_at = TS(nullable=True)


class Audience(WorkspaceKeyed, Base):
    __tablename__ = "audiences"

    key = Column(String, primary_key=True)  # investment | ai_team | ops | preview
    name = Column(String, nullable=False)
    channels = Column(JSONB, nullable=False, default=list, server_default="[]")  # apprise URLs / inbox
    quiet_hours = Column(JSONB, nullable=False, default=dict, server_default="{}")
    delivery = Column(JSONB, nullable=False, default=dict, server_default="{}")  # encrypted destinations and credentials
