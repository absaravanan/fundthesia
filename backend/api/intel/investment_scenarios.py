"""Funded hypothetical portfolios and versioned fund mandates."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.investment_scenario_models import PortfolioScenarioRevision, PortfolioScenarioRun
from db.types import now
from services.auth import Principal, current_principal
from services.investments import access, report_retention, reviews, scenario_editor, scenario_rebase, scenarios
from services.investments.scenario_contracts import (
    SaveMandate,
    SaveScenario,
    SaveScenarioRebase,
    ScenarioRebasePreview,
    ScenarioRunRequest,
)
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings

router = APIRouter(prefix='/intel/investments/scenarios', tags=['portfolio scenarios'])


def mutate(fn, body, principal, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, body, principal)
            db.commit()
            return reviews.json_value(result)
        except IntegrityError as exc:
            raise HTTPException(409, 'Scenario or mandate changed concurrently; reload before saving') from exc


@router.get('/mandate')
def mandate(fund_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        access.node(db, fund_id, 'fund')
        row = scenarios.current_mandate(db, fund_id, parse_as_of(as_of))
        return reviews.json_value(scenarios.mandate_view(row)) if row else None


@router.post('/mandate')
def save_mandate(body: SaveMandate, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(scenarios.save_mandate, body, p, as_of)


@router.post('/revisions')
def save_scenario(body: SaveScenario, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(scenarios.save_scenario, body, p, as_of)


@router.get('/editor-context')
def editor_context(fund_id: str, snapshot_id: str, source_revision_id: str | None = None,
                   as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        return reviews.json_value(scenario_editor.context(db, fund_id, snapshot_id, source_revision_id, min(parse_as_of(as_of), now())))


@router.get('/instrument-options')
def instrument_options(fund_id: str, snapshot_id: str, query: str = Query(default='', max_length=200),
                       after: str | None = Query(default=None, max_length=300), limit: int = Query(default=25, ge=1, le=100),
                       as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        access.node(db, fund_id, 'fund')
        return reviews.json_value(scenario_editor.options(db, fund_id, snapshot_id, min(parse_as_of(as_of), now()), query.strip(), after, limit))


@router.post('/rebase/preview')
def preview_rebase(body: ScenarioRebasePreview, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(scenario_rebase.preview, body, p, as_of)


@router.post('/rebase')
def save_rebase(body: SaveScenarioRebase, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(scenario_rebase.save, body, p, as_of)


@router.get('/revisions')
def revisions(fund_id: str, as_of: str | None = None, limit: int = Query(default=100, ge=1, le=200), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        rows = db.scalars(select(PortfolioScenarioRevision).where(PortfolioScenarioRevision.fund_id == fund_id,
            PortfolioScenarioRevision.recorded_at <= min(parse_as_of(as_of), now())).order_by(PortfolioScenarioRevision.recorded_at.desc()).limit(limit))
        return reviews.json_value(report_retention.visible(rows, lambda row: scenarios.revision_view(db, row)))


@router.get('/revisions/{identifier}')
def revision(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        return reviews.json_value(scenarios.revision_view(db, scenarios.revision(db, identifier, parse_as_of(as_of))))


@router.post('/runs/preview')
def preview(body: ScenarioRunRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(scenarios.preview, body, p, as_of)


@router.post('/runs')
def save_run(body: ScenarioRunRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(scenarios.save_run, body, p, as_of)


@router.get('/runs')
def runs(scenario_revision_id: str, as_of: str | None = None, limit: int = Query(default=50, ge=1, le=200), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        cutoff = min(parse_as_of(as_of), now())
        scenarios.revision(db, scenario_revision_id, cutoff)
        rows = db.scalars(select(PortfolioScenarioRun).where(PortfolioScenarioRun.scenario_revision_id == scenario_revision_id,
            PortfolioScenarioRun.recorded_at <= cutoff).order_by(PortfolioScenarioRun.recorded_at.desc()).limit(limit))
        return reviews.json_value(report_retention.visible(rows, lambda row: {**scenarios.run_view(db, row), 'dependency_status': scenarios.run_status(db, row, cutoff)}))


@router.get('/runs/{identifier}')
def run(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        cutoff = min(parse_as_of(as_of), now())
        row = db.get(PortfolioScenarioRun, identifier)
        if row is None or row.recorded_at > cutoff:
            raise HTTPException(404, 'Scenario run unavailable at this cutoff')
        return reviews.json_value({**scenarios.run_view(db, row), 'dependency_status': scenarios.run_status(db, row, cutoff)})
