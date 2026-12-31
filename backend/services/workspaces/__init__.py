"""Workspace membership and settings services. Callers own their transaction."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.session_models import WorkspaceMember
from db.types import new_id, now, sha256
from db.workspace_models import Workspace, WorkspaceConfigRevision
from services.workspaces.settings import CAPABILITIES, WorkspaceSettings, frontier_settings, generic_settings


class WorkspaceError(ValueError):
    pass


class WorkspaceConflict(WorkspaceError):
    pass


class WorkspaceAccessDenied(WorkspaceError):
    pass


def ensure_frontier(db: Session) -> Workspace:
    row = db.get(Workspace, "frontier")
    if row is None:
        row = Workspace(id="frontier", slug="frontier-labs", name="Frontier Labs", created_by="migration",
                        runtime_ready=True, active_revision=1)
        db.add(row)
        db.flush()
        body = frontier_settings()
        db.add(WorkspaceConfigRevision(id=new_id("wcfg"), workspace_id=row.id, version=1, based_on=0,
                                      body=body, body_hash=sha256(body), created_by="migration",
                                      activated_at=now(), activated_by="migration"))
        db.flush()
    return row


def membership(db: Session, workspace_id: str, user_id: str, *, active=True):
    result = db.execute(select(Workspace, WorkspaceMember).join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
                        .where(Workspace.id == workspace_id, WorkspaceMember.user_id == user_id)
                        .execution_options(populate_existing=True)).first()
    if result is None or (active and result[0].status != "active"):
        raise WorkspaceAccessDenied("workspace not found")
    return result


def create(db: Session, *, name: str, slug: str, user_id: str, request_id: str) -> Workspace:
    # Database uniqueness arbitrates concurrent creation; route maps IntegrityError to 409.
    row = Workspace(id=new_id("ws"), slug=slug, name=name, created_by=user_id, active_revision=1,
                    creation_key=request_id, creation_hash=sha256({"name": name, "slug": slug}))
    db.add(row)
    db.flush()
    db.add(WorkspaceMember(id=new_id("member"), workspace_id=row.id, user_id=user_id, role="admin", permissions=[]))
    body = generic_settings()
    db.add(WorkspaceConfigRevision(id=new_id("wcfg"), workspace_id=row.id, version=1, based_on=0,
                                  body=body, body_hash=sha256(body), created_by=user_id,
                                  activated_at=now(), activated_by=user_id))
    from services import audit
    audit.record(db, actor=f"user:{user_id}", action="workspace.create", target=row.id,
                 detail={"workspace_id": row.id})
    initialize_catalog(db, row, user_id=user_id)
    return row


def initialize_catalog(db: Session, workspace: Workspace, *, user_id: str):
    """A scoped savepoint joins the creation transaction; no per-user copies.

    The directory transaction may create another workspace while its session is
    pinned to the caller's current one. Use a fresh identity map on the SAME
    connection, so the starter config and membership still commit atomically.
    """
    from db.base import SessionLocal
    from infra.workspace import workspace_scope
    from services.workspaces.catalog import bootstrap
    db.flush()
    connection = db.connection()
    with workspace_scope(workspace.id, user_id), SessionLocal(bind=connection, join_transaction_mode="create_savepoint") as scoped:
        bootstrap(scoped, author=f"user:{user_id}")
        scoped.commit()


def active_config(db: Session, workspace: Workspace) -> WorkspaceConfigRevision:
    row = db.scalar(select(WorkspaceConfigRevision).where(WorkspaceConfigRevision.workspace_id == workspace.id,
                                                         WorkspaceConfigRevision.version == workspace.active_revision,
                                                         WorkspaceConfigRevision.activated_at.is_not(None)))
    if row is None:
        raise WorkspaceError("workspace configuration is unavailable")
    return row


def resolved(db: Session, workspace: Workspace) -> dict:
    revision = active_config(db, workspace)
    from services.workspaces.runtime import settings_body
    body = settings_body(workspace, revision)
    from services.workspaces.entity_types import effective
    body["entity_types"] = effective(db, body)
    from services.config import store
    catalog_hash = sha256([(row.pack, row.kind, row.key, row.version, row.body_hash) for row in store.list_objects(db)])
    return {"workspace": {"id": workspace.id, "slug": workspace.slug, "name": workspace.name,
                           "description": workspace.description, "status": workspace.status,
                           "runtime_ready": workspace.runtime_ready},
            "revision": revision.version, "catalog_hash": catalog_hash, "settings": body,
            "navigation": [{**v, "path": CAPABILITIES[v["capability"]]["path"]} for v in body["views"] if v["enabled"]]}


def propose(db: Session, *, workspace: Workspace, body: dict, based_on: int, actor: str, note="") -> WorkspaceConfigRevision:
    # Lock the workspace so concurrent drafts and activations have a total order.
    db.refresh(workspace, with_for_update=True)
    if workspace.active_revision != based_on:
        raise WorkspaceConflict("workspace settings changed; reload before saving")
    if 'runtime' not in body or 'investment' not in body:
        from services.workspaces.runtime import settings_body
        current = settings_body(workspace, active_config(db, workspace))
        body = {**body, **{field: current[field] for field in ('runtime', 'investment') if field not in body}}
    if isinstance(body.get('investment'), dict) and 'monitor_limits' not in body['investment']:
        from services.workspaces.runtime import settings_body
        current = settings_body(workspace, active_config(db, workspace))
        body = {**body, 'investment': {**body['investment'],
            'monitor_limits': (current.get('investment') or {}).get('monitor_limits')}}
    validated = WorkspaceSettings.model_validate(body).model_dump(mode="json")
    from services.workspaces.runtime import validate_references
    validate_references(db, validated)
    from services.workspaces.references import settings_transition
    settings_transition(db, active_config(db, workspace).body, validated)
    version = db.scalar(select(func.max(WorkspaceConfigRevision.version)).where(WorkspaceConfigRevision.workspace_id == workspace.id)) or 0
    row = WorkspaceConfigRevision(id=new_id("wcfg"), workspace_id=workspace.id, version=version + 1,
                                  based_on=based_on, body=validated, body_hash=sha256(validated),
                                  created_by=actor, change_note=note)
    db.add(row)
    db.flush()
    from services import audit
    audit.record(db, actor=f"user:{actor}", action="workspace.config.draft", target=row.id,
                 detail={"workspace_id": workspace.id, "version": row.version, "based_on": based_on})
    return row


def activate(db: Session, *, workspace: Workspace, revision: int, expected_version: int, actor: str) -> WorkspaceConfigRevision:
    db.refresh(workspace, with_for_update=True)
    if workspace.active_revision != expected_version:
        raise WorkspaceConflict("workspace settings changed; reload before publishing")
    row = db.scalar(select(WorkspaceConfigRevision).where(WorkspaceConfigRevision.workspace_id == workspace.id,
                                                         WorkspaceConfigRevision.version == revision))
    if row is None:
        raise WorkspaceError("configuration revision not found")
    if row.activated_at is not None:
        raise WorkspaceConflict("revision already activated; create a new draft to restore old settings")
    if row.based_on != expected_version:
        raise WorkspaceConflict("draft is based on an older configuration; rebase before publishing")
    from services.workspaces.runtime import settings_body, validate_references
    validate_references(db, settings_body(workspace, row))
    from services.workspaces.references import settings_transition
    settings_transition(db, active_config(db, workspace).body, row.body)
    before = workspace.active_revision
    workspace.active_revision, workspace.updated_at = row.version, now()
    row.activated_at, row.activated_by = now(), actor
    from services import audit
    audit.record(db, actor=f"user:{actor}", action="workspace.config.activate", target=row.id,
                 detail={"workspace_id": workspace.id, "before": before, "after": row.version})
    db.flush()
    return row
