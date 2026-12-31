"""Metadata-only recovery across private owners; payloads stay in bound execution."""
from contextlib import contextmanager

from sqlalchemy import select

from db.base import SessionLocal
from infra.jobs.execution import bind_execution
from infra.jobs.policy import PermanentJobError
from infra.workspace import workspace_id, workspace_scope
from services.auth.service import in_service_context


def pending(model, execution, *, statuses, limit=50, identifier=None):
    query = select(model.id, model.owner_id, model.visibility, execution).where(model.status.in_(statuses)).order_by(model.created_at).limit(limit)
    if identifier is not None:
        query = query.where(model.id == identifier)
    with SessionLocal() as db:
        if in_service_context():
            # Only authorization metadata crosses the owner boundary. Requests,
            # prompts, cached results and errors are loaded after binding below.
            return list(db.connection().execute(query.where(model.workspace_id == workspace_id())))
        return list(db.execute(query))


@contextmanager
def recover(owner, visibility, envelope):
    if (not isinstance(envelope, dict) or envelope.get("workspace_id") != workspace_id()
            or owner != envelope.get("user_id") or (visibility == "private" and not owner)):
        raise PermanentJobError("private recovery has no valid original execution binding")
    with bind_execution(envelope):
        if owner is None:
            # A standalone pre-workspace Frontier call has no human inputs.
            # Keep its original public cache identity after validating the
            # legacy envelope, instead of silently adopting a service's cache.
            if workspace_id() != "frontier" or visibility != "workspace":
                raise PermanentJobError("unattributed recovery is confined to legacy Frontier")
            with workspace_scope("frontier"):
                yield
        else:
            yield
