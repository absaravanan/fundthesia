"""Workspace identity and configuration APIs; independent of legacy runtime readiness."""
from dataclasses import replace

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from db.auth_models import User
from db.base import SessionLocal
from db.session_models import WorkspaceMember
from db.types import new_id, now, sha256
from db.workspace_models import Workspace, WorkspaceConfigRevision
from services.auth import Principal, current_identity, workspace_principal
from services.workspaces import WorkspaceConflict, WorkspaceError, activate, create, propose, resolved
from services.workspaces.settings import CAPABILITIES, WorkspaceSettings

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NewWorkspace(Input):
    request_id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    slug: str = Field(pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$", max_length=64)


class EditWorkspace(Input):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=4000)


class ConfigDraft(Input):
    based_on: int = Field(ge=1)
    settings: WorkspaceSettings
    change_note: str = Field(default="", max_length=2000)


class Activation(Input):
    expected_version: int = Field(ge=1)


class MemberGrant(Input):
    user_id: str = Field(min_length=1, max_length=100)
    role: str = Field(pattern=r"^(viewer|analyst|operator|admin)$")
    read_only: bool = False
    audiences: list[str] | None = Field(default=None, max_length=100)


def authorize(db, identity, workspace_id, *, manage=False, archived=False):
    if archived:
        from services.workspaces import WorkspaceAccessDenied, membership
        try:
            workspace, member = membership(db, workspace_id, identity.user_id, active=False)
        except WorkspaceAccessDenied as exc:
            raise HTTPException(404, "workspace not found") from exc
        p = replace(identity, role=member.role, workspace_id=workspace_id, read_only=identity.read_only or member.read_only)
    else:
        p = workspace_principal(db, identity, workspace_id)
        workspace = db.get(Workspace, workspace_id)
    if manage:
        if p.read_only or p.role != "admin":
            raise HTTPException(403, "requires workspace administrator")
        db.refresh(workspace, with_for_update=True)
        # Serialize administration and recheck grants after waiting for a lock.
        if archived:
            try:
                workspace, member = membership(db, workspace_id, identity.user_id, active=False)
            except WorkspaceAccessDenied as exc:
                raise HTTPException(404, "workspace not found") from exc
            p = replace(identity, role=member.role, workspace_id=workspace_id, read_only=identity.read_only or member.read_only)
        else:
            p = workspace_principal(db, identity, workspace_id)
        if p.read_only or p.role != "admin":
            raise HTTPException(403, "requires workspace administrator")
    return workspace, p


def metadata(row):
    return {"id": row.id, "slug": row.slug, "name": row.name, "description": row.description,
            "status": row.status, "revision": row.active_revision, "runtime_ready": row.runtime_ready}


def revision_dict(row):
    return {"version": row.version, "based_on": row.based_on, "settings": row.body,
            "change_note": row.change_note, "created_by": row.created_by,
            "activated": row.activated_at is not None}


@router.get("")
def list_workspaces(identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        rows = db.execute(select(Workspace, WorkspaceMember).join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
                          .where(WorkspaceMember.user_id == identity.user_id).order_by(Workspace.name)).all()
        return [{**metadata(w), "role": m.role, "read_only": identity.read_only or m.read_only} for w, m in rows]


@router.post("", status_code=201)
def create_workspace(body: NewWorkspace, identity: Principal = Depends(current_identity)):
    if identity.read_only:
        raise HTTPException(403, "read-only user")
    with SessionLocal() as db:
        def replay():
            previous = db.scalar(select(Workspace).where(Workspace.created_by == identity.user_id,
                                                         Workspace.creation_key == body.request_id))
            if previous:
                if previous.creation_hash != sha256({"name": body.name, "slug": body.slug}):
                    raise HTTPException(409, "request_id was already used with different workspace details")
                _, p = authorize(db, identity, previous.id, archived=True)
                if p.role == "admin" and not p.read_only:
                    authorize(db, identity, previous.id, manage=True, archived=True)
                    from services.workspaces import initialize_catalog
                    initialize_catalog(db, previous, user_id=identity.user_id)
                    db.commit()
                return metadata(previous)
            return None
        previous = replay()
        if previous:
            return previous
        try:
            row = create(db, name=body.name, slug=body.slug, user_id=identity.user_id, request_id=body.request_id)
            db.commit()
            return metadata(row)
        except IntegrityError as exc:
            db.rollback()
            previous = replay()
            if previous:
                return previous
            raise HTTPException(409, "workspace slug already exists") from exc


@router.get("/{workspace_id}")
def get_workspace(workspace_id: str, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        row, p = authorize(db, identity, workspace_id, archived=True)
        return {**metadata(row), "role": p.role, "read_only": p.read_only}


@router.patch("/{workspace_id}")
def edit_workspace(workspace_id: str, body: EditWorkspace, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        row, p = authorize(db, identity, workspace_id, manage=True)
        row.name, row.description, row.updated_at = body.name, body.description, now()
        from services import audit
        audit.record(db, actor=p.actor, action="workspace.update", target=workspace_id,
                     detail={"workspace_id": workspace_id})
        db.commit()
        return metadata(row)


@router.post("/{workspace_id}/activate-runtime")
def activate_runtime(workspace_id: str, body: Activation, identity: Principal = Depends(current_identity)):
    """Finish setup explicitly; activation never starts ingestion or schedules."""
    from services.workspaces import active_config
    from services.workspaces.runtime import settings_body, validate_references
    with SessionLocal() as db:
        workspace, principal = authorize(db, identity, workspace_id, manage=True)
        if workspace.active_revision != body.expected_version:
            raise HTTPException(409, "shared settings changed; review the active configuration before starting research")
        try:
            revision = active_config(db, workspace)
            if sha256(revision.body) != revision.body_hash:
                raise WorkspaceError("active configuration content changed")
            validate_references(db, settings_body(workspace, revision))
        except (WorkspaceError, ValidationError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if not workspace.runtime_ready:
            workspace.runtime_ready, workspace.updated_at = True, now()
            from services import audit
            audit.record(db, actor=principal.actor, action="workspace.runtime.activate", target=workspace_id,
                         detail={"workspace_id": workspace_id, "revision": revision.version})
        db.commit()
        return metadata(workspace)


@router.get("/{workspace_id}/configuration")
def configuration(workspace_id: str, identity: Principal = Depends(current_identity)):
    from services.auth.permissions import permissions
    from services.workspaces.catalog import runtime_options
    with SessionLocal() as db:
        p = workspace_principal(db, identity, workspace_id, active=False)
        row = db.get(Workspace, workspace_id)
        return {**resolved(db, row), "available_views": [{"capability": key, **value} for key, value in CAPABILITIES.items()],
                "runtime_options": runtime_options(db), "me": {"workspace_id": row.id, "user_id": p.user_id, "role": p.role,
                "audiences": list(p.audiences), "read_only": p.read_only, "permissions": sorted(permissions(p))},
                "permissions": {"manage_settings": p.role == "admin" and not p.read_only,
                                                   "publish_insights": p.at_least("analyst") and not p.read_only}}


@router.get("/{workspace_id}/configuration/revisions")
def revisions(workspace_id: str, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        authorize(db, identity, workspace_id, manage=True)
        return [revision_dict(r) for r in db.scalars(select(WorkspaceConfigRevision)
                .where(WorkspaceConfigRevision.workspace_id == workspace_id)
                .order_by(WorkspaceConfigRevision.version.desc()).limit(100))]


@router.post("/{workspace_id}/configuration/drafts", status_code=201)
def draft(workspace_id: str, body: ConfigDraft, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        row, p = authorize(db, identity, workspace_id, manage=True)
        try:
            settings = body.settings.model_dump(mode="json")
            for field in ("runtime", "investment"):
                if field not in body.settings.model_fields_set:
                    settings.pop(field, None)
            if (body.settings.investment is not None and 'investment' in settings
                    and 'monitor_limits' not in body.settings.investment.model_fields_set):
                settings['investment'].pop('monitor_limits', None)
            revision = propose(db, workspace=row, body=settings,
                               based_on=body.based_on, actor=p.user_id, note=body.change_note)
            db.commit()
            return revision_dict(revision)
        except WorkspaceConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except (WorkspaceError, ValidationError) as exc:
            raise HTTPException(422, str(exc)) from exc


@router.post("/{workspace_id}/configuration/revisions/{version}/activate")
def publish_configuration(workspace_id: str, version: int, body: Activation, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        row, p = authorize(db, identity, workspace_id, manage=True)
        try:
            activate(db, workspace=row, revision=version, expected_version=body.expected_version, actor=p.user_id)
            db.commit()
            return resolved(db, row)
        except WorkspaceConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except WorkspaceError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(422, "configuration is invalid") from exc


def member_dict(user, member):
    return {"user_id": user.user_id, "name": user.name, "email": user.email,
            "role": member.role, "read_only": member.read_only,
            "account_read_only": user.read_only, "audiences": member.audiences}


@router.get("/{workspace_id}/members")
def members(workspace_id: str, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        authorize(db, identity, workspace_id, manage=True)
        return [member_dict(u, m) for u, m in db.execute(select(User, WorkspaceMember)
                .join(WorkspaceMember, WorkspaceMember.user_id == User.user_id)
                .where(WorkspaceMember.workspace_id == workspace_id).order_by(User.name, User.email))]


class NewMember(Input):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    name: str = Field(default="", max_length=160)
    role: str = Field(default="viewer", pattern=r"^(viewer|analyst|operator|admin)$")
    read_only: bool = False
    audiences: list[str] | None = Field(default=None, max_length=100)


@router.post("/{workspace_id}/members", status_code=201)
def add_member(workspace_id: str, body: NewMember, identity: Principal = Depends(current_identity)):
    """Provision or attach by exact email without exposing a global account directory."""
    from sqlalchemy import func, text

    from services import audit
    from services.workspaces import active_config
    email = body.email.lower()
    with SessionLocal() as db:
        row, p = authorize(db, identity, workspace_id, manage=True)
        valid = {a["id"] for a in active_config(db, row).body["audiences"]}
        if body.audiences is not None and (not set(body.audiences) <= valid or len(body.audiences) != len(set(body.audiences))):
            raise HTTPException(422, "audiences must be unique workspace audience identifiers")
        # Account creation is serialized across workspaces as well as this workspace.
        db.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key": "account:" + email})
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        created = user is None
        if created:
            if not body.name:
                raise HTTPException(422, "name is required for a new account")
            user = User(user_id=new_id("user"), name=body.name, email=email, role="viewer", audiences=[])
            db.add(user)
            db.flush()
        if db.scalar(select(WorkspaceMember.id).where(WorkspaceMember.workspace_id == workspace_id,
                                                      WorkspaceMember.user_id == user.user_id)):
            raise HTTPException(409, "this account is already a member; edit their access instead")
        member = WorkspaceMember(id=new_id("member"), workspace_id=workspace_id, user_id=user.user_id,
                                 role=body.role, permissions=[], read_only=body.read_only, audiences=body.audiences)
        db.add(member)
        db.flush()
        audit.record(db, actor=p.actor, action="workspace.member.add", target=member.id,
                     detail={"workspace_id": workspace_id, "user_id": user.user_id, "role": body.role,
                             "account_created": created, "read_only": body.read_only, "audiences": body.audiences})
        db.commit()
        return member_dict(user, member)


@router.put("/{workspace_id}/members/{user_id}")
def grant_member(workspace_id: str, user_id: str, body: MemberGrant, identity: Principal = Depends(current_identity)):
    if body.user_id != user_id:
        raise HTTPException(400, "member identity mismatch")
    with SessionLocal() as db:
        row, p = authorize(db, identity, workspace_id, manage=True)
        db.refresh(row, with_for_update=True)
        if db.get(User, user_id) is None:
            raise HTTPException(404, "user not found")
        if body.audiences is not None:
            from services.workspaces import active_config
            valid = {a["id"] for a in active_config(db, row).body["audiences"]}
            if not set(body.audiences) <= valid or len(body.audiences) != len(set(body.audiences)):
                raise HTTPException(422, "audiences must be unique workspace audience identifiers")
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == workspace_id,
                                                         WorkspaceMember.user_id == user_id))
        if member and member.role == "admin" and (body.role != "admin" or body.read_only):
            others = db.scalar(select(WorkspaceMember.id).join(User, User.user_id == WorkspaceMember.user_id)
                               .where(WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.role == "admin",
                                      WorkspaceMember.read_only.is_(False), User.read_only.is_(False),
                                      WorkspaceMember.user_id != user_id).limit(1))
            if others is None:
                raise HTTPException(409, "workspace requires at least one administrator")
        if member is None:
            member = WorkspaceMember(id=new_id("member"), workspace_id=workspace_id, user_id=user_id,
                                     role=body.role, permissions=[], read_only=body.read_only, audiences=body.audiences)
            db.add(member)
        else:
            member.role = body.role
            if "read_only" in body.model_fields_set:
                member.read_only = body.read_only
            if "audiences" in body.model_fields_set:
                member.audiences = body.audiences
        from services import audit
        audit.record(db, actor=p.actor, action="workspace.member.grant", target=member.id,
                     detail={"workspace_id": workspace_id, "user_id": user_id, "role": body.role,
                             "read_only": member.read_only, "audiences": member.audiences})
        db.commit()
        return {"user_id": user_id, "role": body.role, "read_only": member.read_only, "audiences": member.audiences}


@router.delete("/{workspace_id}/members/{user_id}")
def remove_member(workspace_id: str, user_id: str, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        row, p = authorize(db, identity, workspace_id, manage=True)
        db.refresh(row, with_for_update=True)
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == workspace_id,
                                                         WorkspaceMember.user_id == user_id))
        if member is None:
            raise HTTPException(404, "member not found")
        if member.role == "admin" and db.scalar(select(WorkspaceMember.id).join(User, User.user_id == WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.role == "admin",
                WorkspaceMember.read_only.is_(False), User.read_only.is_(False),
                WorkspaceMember.user_id != user_id).limit(1)) is None:
            raise HTTPException(409, "workspace requires at least one administrator")
        from services import audit
        audit.record(db, actor=p.actor, action="workspace.member.remove", target=member.id,
                     detail={"workspace_id": workspace_id, "user_id": user_id})
        db.delete(member)
        db.commit()
        return {"ok": True}


class WorkspaceStatus(Input):
    status: str = Field(pattern=r"^(active|archived)$")


@router.post("/{workspace_id}/status")
def set_status(workspace_id: str, body: WorkspaceStatus, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        row, p = authorize(db, identity, workspace_id, manage=True, archived=True)
        db.refresh(row, with_for_update=True)
        before = row.status
        row.status, row.updated_at = body.status, now()
        from services import audit
        audit.record(db, actor=p.actor, action="workspace.status", target=workspace_id,
                     detail={"workspace_id": workspace_id, "before": before, "after": body.status})
        db.commit()
        return metadata(row)
