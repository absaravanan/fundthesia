"""Minimal auth (M0): users with ordered roles, audiences, bearer API tokens.

Roles: viewer < analyst < operator < admin. ``read_only`` users (reviewer mode, M9) can never
perform side effects whatever their role. The policy layer (M5) uses :class:`Principal`.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass, field

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from db.auth_models import ROLES, ApiToken, User
from db.base import SessionLocal
from db.types import now


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str
    audiences: tuple[str, ...] = ()
    read_only: bool = False
    agent: str | None = None  # set when an agent acts for this user
    scopes: tuple[str, ...] = field(default_factory=tuple)

    workspace_id: str = "frontier"

    def at_least(self, role: str) -> bool:
        return ROLES.index(self.role) >= ROLES.index(role)

    def as_agent(self, agent_id: str) -> Principal:
        """An agent acting for a user can do no more than that user."""
        return Principal(self.user_id, self.role, self.audiences, self.read_only, agent_id, self.scopes, self.workspace_id)

    @property
    def actor(self) -> str:
        return f"agent:{self.agent}@user:{self.user_id}" if self.agent else f"user:{self.user_id}"


SYSTEM = Principal(user_id="system", role="admin", audiences=("investment", "ai_team", "ops"))


def scopes_narrowed(previous, current):
    old, new = set(previous or ()), set(current or ())
    old_packs = {s[5:] for s in old if s.startswith("pack:")}
    new_packs = {s[5:] for s in new if s.startswith("pack:")}
    if new_packs and "*" not in new_packs and (not old_packs or "*" in old_packs or not old_packs <= new_packs):
        return True
    return bool({s for s in old if not s.startswith("pack:")} - {s for s in new if not s.startswith("pack:")})


def intersect_scopes(previous, current):
    old, new = set(previous or ()), set(current or ())
    old_packs = {s[5:] for s in old if s.startswith("pack:")}
    new_packs = {s[5:] for s in new if s.startswith("pack:")}
    a = None if not old_packs or "*" in old_packs else old_packs
    b = None if not new_packs or "*" in new_packs else new_packs
    restricted = b if a is None else a if b is None else a & b
    result = {s for s in old & new if not s.startswith("pack:")}
    if restricted is not None:
        result.update("pack:" + key for key in restricted or {""})
    return tuple(sorted(result))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(db: Session, *, user_id: str, email: str, role: str = "viewer", name: str = "",
                audiences: list[str] | None = None, read_only: bool = False,
                workspace_id: str | None = "frontier") -> User:
    if user_id == "system" or user_id.startswith("__"):
        raise ValueError("reserved system identity")
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    u = db.get(User, user_id)
    if u is None:
        u = User(user_id=user_id, email=email, role=role, name=name or user_id, audiences=audiences or [],
                 read_only=read_only)
        db.add(u)
    else:
        u.role, u.audiences, u.read_only = role, audiences or u.audiences, read_only
    db.flush()
    # This is an explicit provisioning helper, not a login-time membership grant.
    if workspace_id is not None:
        from sqlalchemy import select

        from db.session_models import WorkspaceMember
        from db.types import new_id
        from services.workspaces import ensure_frontier
        if workspace_id == "frontier":
            ensure_frontier(db)
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == workspace_id,
                                                         WorkspaceMember.user_id == user_id))
        if member is None:
            db.add(WorkspaceMember(id=new_id("member"), workspace_id=workspace_id, user_id=user_id,
                                   role=role, permissions=[], read_only=read_only,
                                   audiences=list(u.audiences or []) if workspace_id == "frontier" or audiences is not None else None))
        else:
            member.role = role
            member.read_only = read_only
            if audiences is not None:
                member.audiences = list(audiences)
        db.flush()
    return u


def issue_token(db: Session, user_id: str, *, label: str = "", token: str | None = None) -> str:
    token = token or secrets.token_urlsafe(32)
    if db.get(ApiToken, hash_token(token)) is None:
        db.add(ApiToken(token_hash=hash_token(token), user_id=user_id, label=label))
        db.flush()
    return token


def principal_for_token(db: Session, token: str) -> Principal | None:
    row = db.get(ApiToken, hash_token(token))
    if row is None or row.revoked_at is not None:
        return None
    u = db.get(User, row.user_id)
    if u is None:
        return None
    from sqlalchemy import select

    from db.session_models import WorkspaceMember
    from db.workspace_models import Workspace
    selected = db.execute(select(Workspace, WorkspaceMember).join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
                          .where(WorkspaceMember.user_id == u.user_id, Workspace.status == "active")
                          .order_by((Workspace.id != "frontier"), Workspace.created_at).limit(1)).first()
    return Principal(user_id=u.user_id, role=selected[1].role if selected else "viewer",
                     audiences=tuple(u.audiences or []), read_only=u.read_only,
                     scopes=tuple(selected[1].permissions or []) if selected else (),
                     workspace_id=selected[0].id if selected else "")


def revoke(db: Session, token: str) -> None:
    row = db.get(ApiToken, hash_token(token))
    if row:
        row.revoked_at = now()


def ensure_demo_users(db: Session) -> None:
    """Dev/demo principals. The reviewer token is read-only (reviewer mode)."""
    import settings

    if not settings.DEMO_USERS_ENABLED:
        return
    # Seed missing demo accounts once. Never restore grants removed by an administrator.
    for uid, email, role, audiences, readonly in [
        ("admin", "admin@frontier-intel.local", "admin", ["investment", "ai_team", "ops"], False),
        (settings.DEMO_USER_ID, "demo@frontier-intel.local", "analyst", ["investment", "ai_team"], False),
        ("reviewer", "reviewer@frontier-intel.local", "analyst", ["investment", "ai_team"], True),
    ]:
        if db.get(User, uid) is None:
            create_user(db, user_id=uid, email=email, role=role, audiences=audiences, read_only=readonly)
    issue_token(db, settings.DEMO_USER_ID, label="demo", token=settings.DEMO_TOKEN)
    issue_token(db, "reviewer", label="reviewer", token=settings.REVIEWER_TOKEN)
    if settings.ADMIN_TOKEN:
        issue_token(db, "admin", label="admin", token=settings.ADMIN_TOKEN)


def current_identity(request: Request = None, authorization: str | None = Header(default=None),
                      x_token: str | None = Header(default=None)) -> Principal:
    if request is not None:
        selected = request.path_params.get("workspace_id")
        header = request.headers.get("X-Workspace-ID")
        if selected and header and selected != header:
            raise HTTPException(400, "workspace context mismatch")
    token = x_token if isinstance(x_token, str) else None
    if isinstance(authorization, str) and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token and request is not None:
        from services.auth.sessions import session_principal
        with SessionLocal() as db:
            p = session_principal(db, request)
        if p is not None:
            return p
        raise HTTPException(401, "missing bearer token or session")
    if not token:
        raise HTTPException(401, "missing bearer token or session")
    with SessionLocal() as db:
        p = principal_for_token(db, token)
    if p is None:
        raise HTTPException(401, "invalid token")
    return p



def bound_principal(principal: Principal) -> Principal:
    """Membership changes may narrow an execution's authority, never expand it."""
    from dataclasses import replace

    from infra.workspace import current_scope

    scope = current_scope()
    authority = scope.authority
    if authority is None or (principal.workspace_id, principal.user_id) != (scope.workspace_id, scope.user_id):
        return principal
    return replace(principal, role=min((authority.role, principal.role), key=ROLES.index),
                   read_only=authority.read_only or principal.read_only,
                   audiences=tuple(a for a in authority.audiences if a in principal.audiences),
                   scopes=intersect_scopes(authority.scopes, principal.scopes))


def workspace_principal(db: Session, identity: Principal, workspace_id: str, *, active: bool = True) -> Principal:
    """Select a workspace through membership, never through the global user role."""
    from dataclasses import replace

    from services.workspaces import WorkspaceAccessDenied, active_config, membership

    try:
        workspace, member = membership(db, workspace_id, identity.user_id, active=active)
    except WorkspaceAccessDenied as exc:
        raise HTTPException(404, "workspace not found") from exc
    if member.role not in ROLES:
        raise HTTPException(403, "invalid workspace role")
    settings = active_config(db, workspace).body
    audiences = tuple(a["id"] for a in settings["audiences"])
    if member.audiences is not None:
        audiences = tuple(a for a in audiences if a in member.audiences)
    return bound_principal(replace(identity, workspace_id=workspace.id, role=member.role,
                   read_only=identity.read_only or member.read_only or workspace.status != "active",
                   scopes=tuple(member.permissions or []), audiences=audiences))


def current_principal(request: Request = None, authorization: str | None = Header(default=None),
                      x_token: str | None = Header(default=None)) -> Principal:
    from db.workspace_models import Workspace

    identity = current_identity(request=request, authorization=authorization, x_token=x_token)
    path_workspace = request.path_params.get("workspace_id") if request is not None else None
    header_workspace = request.headers.get("X-Workspace-ID") if request is not None else None
    if path_workspace and header_workspace and path_workspace != header_workspace:
        raise HTTPException(400, "workspace context mismatch")
    selected = path_workspace or header_workspace or identity.workspace_id
    with SessionLocal() as db:
        from services.workspaces.capabilities import archived_read
        read_archive = request is not None and archived_read(request.url.path, request.method)
        principal = workspace_principal(db, identity, selected, active=not read_archive)
        workspace = db.get(Workspace, selected)
        # Never expose unscoped legacy services to a new workspace during migration.
        if not workspace.runtime_ready:
            raise HTTPException(409, "workspace runtime is not enabled yet")
        if request is not None:
            from services.workspaces import active_config
            from services.workspaces.capabilities import require_path
            from services.workspaces.runtime import settings_body
            require_path(settings_body(workspace, active_config(db, workspace)), request.url.path)
        return principal


def require(role: str):
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if not p.at_least(role):
            raise HTTPException(403, f"requires role {role}")
        return p

    return dep
