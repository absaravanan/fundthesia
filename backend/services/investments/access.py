"""Service-level investment authorization; HTTP and tools share these guards."""
from fastapi import HTTPException

from db.data_models import Evidence
from db.kg_models import Node
from db.types import now
from db.workspace_models import Workspace
from infra.workspace import current_scope
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings


def writer(db, principal, *, capability_path="/intel/portfolio", role="analyst", permission=None):
    scope = current_scope()
    if (principal.workspace_id, principal.user_id) != (scope.workspace_id, scope.user_id):
        raise HTTPException(403, "Investment authority does not match the executing workspace")
    workspace = db.get(Workspace, scope.workspace_id, populate_existing=True)
    if workspace is None or workspace.status != "active" or not workspace.runtime_ready:
        raise HTTPException(409, "Workspace research is unavailable or archived")
    require_path(resolved_settings(db), capability_path)
    require_path(resolved_settings(db, pinned=False), capability_path)
    if principal.read_only or not principal.at_least(role):
        raise HTTPException(403, f"This action requires writable {role} access")
    from db.auth_models import User
    from services.auth import workspace_principal
    user = db.get(User, principal.user_id, populate_existing=True)
    if user is None or user.read_only:
        raise HTTPException(403, "This account is unavailable or read-only")
    fresh = workspace_principal(db, principal, scope.workspace_id)
    if fresh.read_only or not fresh.at_least(role):
        raise HTTPException(403, "Workspace authority changed; reload before saving")
    if permission:
        from sqlalchemy import select

        from db.session_models import WorkspaceMember
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == scope.workspace_id,
            WorkspaceMember.user_id == principal.user_id).execution_options(populate_existing=True))
        if member is None or (principal.scopes and permission not in principal.scopes) or (
                member.permissions and permission not in member.permissions):
            raise HTTPException(403, f"This action requires {permission}")


def node(db, identifier, kind=None):
    row = db.get(Node, identifier)
    if row is None or row.redirect_to or (kind and row.kind != kind):
        raise HTTPException(404, "Research record not found")
    return row


def evidence(db, identifier, *, shared=False):
    row = db.get(Evidence, identifier)
    if row is None or row.available_at is None or row.available_at > now():
        raise HTTPException(404, "Eligible supporting evidence not found")
    if shared and row.visibility != "workspace":
        raise HTTPException(422, "Private evidence cannot support a shared financial observation")
    from services.evidence.access import require_private_access
    require_private_access(db, row)
    return row


def live(as_of=None, effective_at=None, knowledge_cutoff=None):
    if as_of or effective_at or knowledge_cutoff:
        raise HTTPException(409, "Historical views are read-only; return to live")
