"""Equity model revisions and bounded deterministic valuation runs."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.investment_valuation_models import ValuationModelRevision, ValuationRun
from db.types import now
from services.auth import Principal, current_principal
from services.investments import access, report_retention, reviews, valuation, valuation_catalog
from services.investments.paging import Page
from services.investments.valuation_contracts import SaveValuationModel, ValuationRunRequest
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings

router = APIRouter(prefix='/intel/investments/valuation', tags=['investment valuations'])


def mutate(fn, body, principal, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, body, principal)
            db.commit()
            return reviews.json_value(result)
        except IntegrityError as exc:
            raise HTTPException(409, 'Valuation inputs changed concurrently; reload before saving') from exc


@router.post('/models')
def save_model(body: SaveValuationModel, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(valuation.save_model, body, p, as_of)


@router.get('/models')
def list_models(fund_id: str | None = None, instrument_id: str | None = None, as_of: str | None = None,
        thesis_id: str | None = None, published_assumption_id: str | None = None,
        current_only: bool = False, paged: bool = False, cursor: str | None = None,
        limit: int = Query(default=100, ge=1, le=200), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        paging = Page(resource='valuation_models', filters={'fund_id': fund_id, 'instrument_id': instrument_id,
            'thesis_id': thesis_id, 'published_assumption_id': published_assumption_id, 'current_only': current_only},
            cutoff=min(parse_as_of(as_of), now()) if not paged else parse_as_of(as_of), explicit_cutoff=bool(as_of), paged=paged, cursor=cursor)
        query = valuation_catalog.models_query(paging.cutoff, fund_id=fund_id, instrument_id=instrument_id,
            thesis_id=thesis_id, published_assumption_id=published_assumption_id, current_only=current_only)
        return reviews.json_value(report_retention.visible_page(paging.finish(db, query, ValuationModelRevision, lambda row: row, limit),
            lambda row: valuation.model_view(db, row)))


@router.get('/portfolio-summary')
def portfolio_summary(fund_id: str, snapshot_id: str | None = None, as_of: str | None = None, cursor: str | None = None,
                      limit: int = Query(default=10, ge=1, le=25), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        paging = Page(resource='valuation_portfolio', filters={'fund_id': fund_id, 'snapshot_id': snapshot_id},
            cutoff=parse_as_of(as_of), explicit_cutoff=bool(as_of), paged=True, cursor=cursor)
        return reviews.json_value(valuation_catalog.portfolio(db, fund_id, snapshot_id, paging, limit))


@router.get('/thesis-models')
def thesis_models(fund_id: str, thesis_id: str, as_of: str | None = None, cursor: str | None = None,
                  limit: int = Query(default=10, ge=1, le=25), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        paging = Page(resource='valuation_thesis', filters={'fund_id': fund_id, 'thesis_id': thesis_id},
            cutoff=parse_as_of(as_of), explicit_cutoff=bool(as_of), paged=True, cursor=cursor)
        return reviews.json_value(valuation_catalog.linked_models(db, paging, fund_id=fund_id, thesis_id=thesis_id, limit=limit))


@router.get('/candidate-models')
def candidate_models(fund_id: str, snapshot_id: str, as_of: str | None = None, cursor: str | None = None,
                     limit: int = Query(default=10, ge=1, le=25), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        paging = Page(resource='valuation_candidates', filters={'fund_id': fund_id, 'snapshot_id': snapshot_id},
            cutoff=parse_as_of(as_of), explicit_cutoff=bool(as_of), paged=True, cursor=cursor)
        return reviews.json_value(valuation_catalog.candidate_models(db, paging, fund_id=fund_id, snapshot_id=snapshot_id, limit=limit))


@router.get('/models/{identifier}')
def model(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        return reviews.json_value(valuation.model_view(db, valuation.get_model(db, identifier, parse_as_of(as_of))))


@router.post('/runs/preview')
def preview(body: ValuationRunRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(valuation.preview, body, p, as_of)


@router.post('/runs')
def run(body: ValuationRunRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(valuation.save_run, body, p, as_of)


@router.get('/runs')
def runs(model_revision_id: str, as_of: str | None = None, paged: bool = False, cursor: str | None = None,
         limit: int = Query(default=50, ge=1, le=200), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        paging = Page(resource='valuation_runs', filters={'model_revision_id': model_revision_id},
            cutoff=parse_as_of(as_of) if paged else min(parse_as_of(as_of), now()), explicit_cutoff=bool(as_of), paged=paged, cursor=cursor)
        valuation.get_model(db, model_revision_id, paging.cutoff)
        query = select(ValuationRun).where(ValuationRun.model_revision_id == model_revision_id, ValuationRun.knowledge_cutoff <= paging.cutoff)
        page = paging.finish(db, query, ValuationRun, lambda row: row, limit)
        return reviews.json_value(report_retention.visible_page(page,
            lambda row: {**valuation.run_view(db, row), 'dependency_status': valuation.run_status(db, row, paging.cutoff)}))


@router.get('/runs/{identifier}')
def get_run(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        row = db.get(ValuationRun, identifier)
        if row is None or row.recorded_at > min(parse_as_of(as_of), now()):
            raise HTTPException(404, 'Valuation run not found at this cutoff')
        return reviews.json_value({**valuation.run_view(db, row), "dependency_status": valuation.run_status(db, row, parse_as_of(as_of))})
