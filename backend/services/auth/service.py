"""Trusted workspace automation identity, separate from every human member.

Only server entrypoints establish this context. A reserved ID or a Principal
constructed from request data alone never grants automation privileges.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from db.base import SessionLocal
from db.workspace_models import Workspace, WorkspaceConfigRevision
from infra.workspace import current_scope, workspace_scope
from services.auth import SYSTEM, Principal, bound_principal, workspace_principal

SERVICE_USER_ID = "__workspace_service__"
_SERVICE_WORKSPACE = ContextVar("fundthesia_service_workspace", default=None)


def in_service_context() -> bool:
    scope = current_scope()
    return _SERVICE_WORKSPACE.get() == scope.workspace_id and scope.user_id == SERVICE_USER_ID


@contextmanager
def workspace_service(workspace_id: str):
    """Enter from a trusted scheduler/worker, with no human's private material."""
    with workspace_scope(workspace_id, SERVICE_USER_ID):
        with SessionLocal() as db:
            workspace = db.get(Workspace, workspace_id)
            if workspace is None or workspace.status != "active" or not workspace.runtime_ready:
                raise PermissionError("workspace automation is unavailable")
        token = _SERVICE_WORKSPACE.set(workspace_id)
        try:
            yield execution_principal()
        finally:
            _SERVICE_WORKSPACE.reset(token)


def execution_principal() -> Principal:
    """Resolve the bound human or trusted automation, never a global admin."""
    scope = current_scope()
    if in_service_context():
        from sqlalchemy import select

        from db.types import sha256
        from services.workspaces.runtime import settings_body
        with SessionLocal() as db:
            workspace = db.get(Workspace, scope.workspace_id)
            if workspace is None or workspace.status != "active" or not workspace.runtime_ready:
                raise PermissionError("workspace automation is unavailable")
            version = scope.configuration_revision or workspace.active_revision
            revision = db.scalar(select(WorkspaceConfigRevision).where(
                WorkspaceConfigRevision.workspace_id == workspace.id, WorkspaceConfigRevision.version == version,
                WorkspaceConfigRevision.activated_at.is_not(None)))
            if revision is None or sha256(revision.body) != revision.body_hash:
                raise PermissionError("workspace automation configuration is unavailable")
            audiences = tuple(a["id"] for a in settings_body(workspace, revision)["audiences"])
        return _bounded(Principal(SERVICE_USER_ID, "operator", audiences=audiences, scopes=("pack:*",), workspace_id=scope.workspace_id))
    if scope.user_id:
        from db.auth_models import User
        with SessionLocal() as db:
            user = db.get(User, scope.user_id)
            if user is None or user.user_id.startswith("__"):
                raise PermissionError("execution actor is unavailable")
            return _bounded(workspace_principal(db, Principal(user.user_id, "viewer", read_only=user.read_only), scope.workspace_id))
    if scope.workspace_id == "frontier":
        # Compatibility for standalone legacy CLI calls, confined to its data.
        return SYSTEM
    raise PermissionError("workspace execution requires a human or explicit service principal in trusted context")


def _bounded(principal):
    return bound_principal(principal)
