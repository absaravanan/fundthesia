"""Durable workspace/actor/configuration envelope for queued execution.

Queue producers capture trusted context, never accept it from API task arguments.
Consumers bind it before any scoped persistence, retry or result-cache access.
"""
from contextlib import contextmanager

from sqlalchemy import select

from db.auth_models import User
from db.base import SessionLocal
from db.config_models import ConfigObject
from db.types import sha256
from db.workspace_models import Workspace, WorkspaceConfigRevision
from infra.jobs.policy import PermanentJobError
from infra.workspace import WorkspaceAuthority, current_scope, workspace_scope
from services.auth import ROLES, Principal, scopes_narrowed, workspace_principal
from services.auth.service import SERVICE_USER_ID, execution_principal, in_service_context, workspace_service

EXECUTION_KWARG = "_workspace_execution"


def active_workspace_ids() -> list[str]:
    """Deployment scheduler directory; returns IDs only, no domain content."""
    with SessionLocal() as db:
        return list(db.scalars(select(Workspace.id).where(Workspace.status == "active", Workspace.runtime_ready.is_(True))))


def capture_execution() -> dict:
    scope = current_scope()
    with SessionLocal() as db:
        workspace = db.get(Workspace, scope.workspace_id)
        if workspace is None or workspace.status != "active":
            raise PermanentJobError("job workspace is unavailable")
        revision = scope.configuration_revision or workspace.active_revision
        config = db.scalar(select(WorkspaceConfigRevision).where(WorkspaceConfigRevision.workspace_id == workspace.id,
                           WorkspaceConfigRevision.version == revision, WorkspaceConfigRevision.activated_at.is_not(None)))
        if config is None or sha256(config.body) != config.body_hash:
            raise PermanentJobError("job workspace configuration is unavailable")
        if scope.config_pins is not None:
            pins = dict(scope.config_pins)
        else:
            pins = {f"{r.pack}/{r.kind}/{r.key}": r.version for r in db.scalars(select(ConfigObject).where(ConfigObject.status == "active"))}
        envelope = {"version": 1, "workspace_id": scope.workspace_id, "user_id": scope.user_id,
                    "configuration_revision": revision, "configuration_hash": config.body_hash, "pins": pins}
        if scope.user_id == SERVICE_USER_ID:
            if not in_service_context():
                raise PermanentJobError("untrusted workspace automation identity")
            envelope["execution_kind"] = "service"
            p = execution_principal()
            envelope.update(role=p.role, read_only=p.read_only, audiences=list(p.audiences), scopes=list(p.scopes))
        elif scope.user_id:
            user = db.get(User, scope.user_id)
            if user is None:
                raise PermanentJobError("job actor is unavailable")
            p = execution_principal()
            envelope.update(role=p.role, read_only=p.read_only, audiences=list(p.audiences), scopes=list(p.scopes))
        return envelope


@contextmanager
def bind_execution(envelope: dict | None):
    # Only jobs queued before the workspace migration may lack the envelope.
    # Their entire legacy dataset belongs to Frontier; never inherit a worker's
    # previous task context or resolve an arbitrary workspace from task kwargs.
    if envelope is None:
        with workspace_scope("frontier"):
            envelope = capture_execution()
    if not isinstance(envelope, dict) or envelope.get("version") != 1:
        raise PermanentJobError("invalid workspace execution envelope")
    try:
        wid, actor, revision = envelope["workspace_id"], envelope.get("user_id"), envelope["configuration_revision"]
        pins = tuple(sorted(envelope["pins"].items()))
        if not isinstance(wid, str) or not isinstance(revision, int) or any(not isinstance(k, str) or not isinstance(v, int) for k, v in pins):
            raise ValueError("invalid execution configuration")
        if actor is not None and (not isinstance(actor, str) or envelope.get("role", "viewer") not in ROLES):
            raise ValueError("invalid execution authority")
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise PermanentJobError("invalid workspace execution envelope") from exc
    authority = WorkspaceAuthority(envelope.get("role", "viewer"), bool(envelope.get("read_only")),
                                   tuple(envelope.get("audiences") or ()), tuple(envelope.get("scopes") or ())) if actor and envelope.get("role") else None
    with workspace_scope(wid, actor, configuration_revision=revision, config_pins=pins, authority=authority):
        with SessionLocal() as db:
            workspace = db.get(Workspace, wid)
            if workspace is None or workspace.status != "active" or not workspace.runtime_ready:
                raise PermanentJobError("job workspace runtime is unavailable")
            config = db.scalar(select(WorkspaceConfigRevision).where(WorkspaceConfigRevision.workspace_id == wid,
                               WorkspaceConfigRevision.version == revision, WorkspaceConfigRevision.activated_at.is_not(None)))
            if config is None or config.body_hash != envelope.get("configuration_hash") or sha256(config.body) != config.body_hash:
                raise PermanentJobError("queued workspace configuration changed or is unavailable")
            if actor == SERVICE_USER_ID:
                if envelope.get("execution_kind") != "service":
                    raise PermanentJobError("untrusted workspace automation envelope")
            elif actor:
                user = db.get(User, actor)
                if user is None:
                    raise PermanentJobError("job actor is unavailable")
                try:
                    p = workspace_principal(db, Principal(user_id=user.user_id, role="viewer", read_only=user.read_only), wid)
                except Exception as exc:
                    raise PermanentJobError("job actor no longer has workspace access") from exc
                if (ROLES.index(p.role) < ROLES.index(envelope.get("role", "viewer"))
                        or (p.read_only and not envelope.get("read_only"))
                        or not set(envelope.get("audiences", [])) <= set(p.audiences)
                        or scopes_narrowed(envelope.get("scopes"), p.scopes)):
                    raise PermanentJobError("job actor permissions changed; enqueue again with current permissions")
        if actor is None or actor == SERVICE_USER_ID:
            with workspace_service(wid):
                yield current_scope()
        else:
            yield current_scope()
