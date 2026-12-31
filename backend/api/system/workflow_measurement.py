"""Human agreement and immutable workflow-value measurements in Quality & evaluation."""
from fastapi import APIRouter, Depends
from sqlalchemy import select

from api.common import parse_as_of, writer
from api.system.research_evaluation import mutate
from db.base import SessionLocal
from db.types import now
from db.workflow_measurement_models import WorkflowMeasurementProtocol
from services.auth import Principal
from services.auth.permissions import permission
from services.evals import research, workflow_value
from services.evals.workflow_contracts import AgreeWorkflowProtocol, RecordWorkflowObservation, RegisterWorkflowProtocol
from services.investments import reviews

router = APIRouter(prefix='/system/quality/workflow', tags=['workflow value measurements'])


@router.get('')
def protocols(as_of: str | None = None, p: Principal = Depends(permission('console:view_evals'))):
    with SessionLocal() as db:
        research.readable(db)
        rows = db.scalars(select(WorkflowMeasurementProtocol).where(WorkflowMeasurementProtocol.recorded_at <= min(parse_as_of(as_of), now()))
            .order_by(WorkflowMeasurementProtocol.recorded_at.desc(), WorkflowMeasurementProtocol.id.desc()).limit(100))
        return reviews.json_value([workflow_value.view(row) for row in rows])


@router.post('')
def register(body: RegisterWorkflowProtocol, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(workflow_value.register, body, p, as_of)


@router.get('/{identifier}')
def detail(identifier: str, as_of: str | None = None, p: Principal = Depends(permission('console:view_evals'))):
    with SessionLocal() as db:
        research.readable(db)
        return reviews.json_value(workflow_value.detail(db, identifier, min(parse_as_of(as_of), now())))


@router.post('/{identifier}/agreement')
def agreement(identifier: str, body: AgreeWorkflowProtocol, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(lambda db, value, principal: workflow_value.agree(db, identifier, value, principal), body, p, as_of)


@router.post('/{identifier}/observations')
def observation(identifier: str, body: RecordWorkflowObservation, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(lambda db, value, principal: workflow_value.observe(db, identifier, value, principal), body, p, as_of)


@router.post('/{identifier}/finalize')
def finalize(identifier: str, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(workflow_value.finalize, identifier, p, as_of)
