"""Short-lived one-use approvals bound to the exact operation, arguments and resource versions."""
from datetime import timedelta

from sqlalchemy import select

from db.base import SessionLocal
from db.config_models import ConfigObject, OperationApproval, PackHead
from db.types import new_id, now, sha256
from infra.workspace import workspace_id


def binding(db, operation: str, arguments: dict, principal_id: str) -> str:
    from services.llm.roles import POLICY_FILE

    resources = []
    for key in ("draft_ids", "draft_id"):
        ids = arguments.get(key) or []
        if isinstance(ids, str):
            ids = [ids]
        for row in db.execute(select(ConfigObject).where(ConfigObject.id.in_(ids))).scalars():
            resources.append((row.id, row.version, sha256(row.body), row.status))
    from db.background_models import BackgroundTask
    from db.insight_models import Insight
    from db.platform_models import Connection, Schedule
    from db.workflow_models import WorkflowRun
    for field, model, _primary in (("schedule_id", Schedule, "schedule_id"), ("source_id", Connection, "connection_id"),
                                  ("run_id", WorkflowRun, "id"), ("task_id", BackgroundTask, "id"),
                                  ("insight_id", Insight, "id")):
        resource = db.get(model, arguments[field]) if arguments.get(field) else None
        if resource is not None:
            resources.append((field, str(arguments[field]), sha256({c.name: getattr(resource, c.name)
                                                                  for c in resource.__table__.columns})))
    if operation == 'portfolio_action':
        # The shared adapter nests identifiers under path/body. Bind mutable
        # product resources as well as the exact operation arguments.
        from db.workspace_models import Workspace
        workspace = db.get(Workspace, workspace_id())
        resources.append(('workspace_configuration', workspace.active_revision if workspace else None))
        if arguments.get('attachment_id'):
            from services.chat import attachments
            attachment = attachments.get(db, arguments['attachment_id'])
            resources.append(('attachment', attachment.id, attachment.blob_key, attachment.updated_at))
        for identifier in (arguments.get('path') or {}).values():
            for model in (Schedule, Connection, Insight, WorkflowRun, ConfigObject):
                resource = db.get(model, identifier)
                if resource is not None:
                    resources.append((model.__tablename__, identifier, sha256({c.name: getattr(resource, c.name)
                        for c in resource.__table__.columns})))
    releases = [(h.pack, h.release_id) for h in db.execute(select(PackHead).order_by(PackHead.pack)).scalars()]
    return sha256({"workspace_id": workspace_id(), "operation": operation, "arguments": arguments, "principal": principal_id,
                   "resources": sorted(resources, key=str), "releases": releases,
                   "policy": sha256(POLICY_FILE.read_text())})


def issue(operation: str, arguments: dict, principal_id: str, *, challenge_key: str | None = None) -> str:
    with SessionLocal() as db:
        digest = binding(db, operation, arguments, principal_id)
        aid = "approval_" + sha256([challenge_key, digest]) if challenge_key else new_id("approval")
        existing = db.get(OperationApproval, aid)
        if existing is not None:
            return existing.id
        row = OperationApproval(id=aid, principal_id=principal_id, operation=operation,
                                binding_digest=digest,
                                expires_at=now() + timedelta(minutes=10))
        db.add(row)
        db.commit()
        return row.id


def consume(token: str, operation: str, arguments: dict, principal_id: str) -> bool:
    with SessionLocal() as db:
        row = db.execute(select(OperationApproval).where(OperationApproval.id == token)
                         .with_for_update()).scalar_one_or_none()
        if (row is None or row.consumed_at is not None or row.expires_at <= now()
                or row.principal_id != principal_id or row.operation != operation
                or row.binding_digest != binding(db, operation, arguments, principal_id)):
            return False
        row.consumed_at = now()
        db.commit()
        return True


def decline(token: str, principal_id: str) -> None:
    """A declined challenge must never remain redeemable later."""
    with SessionLocal() as db:
        row = db.execute(select(OperationApproval).where(OperationApproval.id == token).with_for_update()).scalar_one_or_none()
        if row is not None and row.principal_id == principal_id and row.consumed_at is None:
            row.consumed_at = now()
            db.commit()
