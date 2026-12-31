"""Private queued investment calculations, separate from financial acceptance."""
from fastapi import APIRouter, Depends

from api.common import parse_as_of, writer
from db.base import SessionLocal
from services.auth import Principal
from services.background import runner
from services.investments import access, workflow_previews
from services.investments.report_contracts import InvestmentReportSelection
from services.investments.scenario_contracts import ScenarioSelection
from services.investments.valuation_contracts import ValuationSelection
from services.workflow.clock import Clock

router = APIRouter(prefix='/intel/investments/workflow-previews', tags=['investment previews'])


def clock(as_of):
    return Clock.replay(parse_as_of(as_of)) if as_of else Clock.live()


@router.post('/valuation', status_code=202)
async def valuation(body: ValuationSelection, as_of: str | None = None, p: Principal = Depends(writer)):
    return await workflow_previews.launch('valuation', body.model_dump(mode='json'), p, clock(as_of))


@router.post('/scenarios', status_code=202)
async def scenarios(body: ScenarioSelection, as_of: str | None = None, p: Principal = Depends(writer)):
    return await workflow_previews.launch('scenarios', body.model_dump(mode='json'), p, clock(as_of))


@router.get('/tasks/{identifier}')
def output(identifier: str, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        return workflow_previews.output(db, workflow_previews.task(db, identifier, p), p)


@router.post('/reports', status_code=202)
async def reports(body: InvestmentReportSelection, as_of: str | None = None, p: Principal = Depends(writer)):
    return await workflow_previews.launch('reports', body.model_dump(mode='json'), p, clock(as_of))


@router.post('/tasks/{identifier}/cancel')
def cancel(identifier: str, as_of: str | None = None, p: Principal = Depends(writer)):
    access.live(as_of)
    with SessionLocal() as db:
        access.writer(db, p)
        workflow_previews.task(db, identifier, p)
    return {'cancelled': runner.cancel(identifier)}


@router.post('/tasks/{identifier}/restart-interrupted', status_code=202)
async def restart(identifier: str, as_of: str | None = None, p: Principal = Depends(writer)):
    from services.investments import preview_recovery
    access.live(as_of)
    return await preview_recovery.restart(identifier, p)


@router.post('/tasks/{identifier}/finalize-cancellation')
def finalize(identifier: str, as_of: str | None = None, p: Principal = Depends(writer)):
    from services.investments import preview_recovery
    access.live(as_of)
    return preview_recovery.finalize_cancellation(identifier, p)
