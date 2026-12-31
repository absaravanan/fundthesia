"""Financial metrics and owner-private expectations used in investment reviews."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.investment_metric_models import ExpectationComparison, ExpectationRevision, MetricDefinition, MetricObservation
from db.types import now
from services.auth import Principal, current_principal
from services.investments import access, metrics, report_retention
from services.investments.metric_contracts import (
    ComparisonPage,
    ComparisonRequest,
    ExpectationPage,
    ExpectationRequest,
    ExpectationView,
    FinancialObservationPage,
    FinancialObservationRequest,
    FinancialObservationView,
    FindingComparisonRequest,
    MetricDefinitionRequest,
    MetricDefinitionView,
)
from services.investments.metric_contracts import (
    ExpectationComparison as ComparisonView,
)
from services.investments.paging import Page

router = APIRouter(prefix="/intel/investments", tags=["investment research"])


def mutate(fn, body, p, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, body, p)
            db.commit()
            return result
        except IntegrityError as exc:
            raise HTTPException(409, "Financial inputs changed concurrently; reload before saving") from exc


@router.get("/metrics", response_model=list[MetricDefinitionView], response_model_exclude_unset=True)
def definitions(as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        rows = db.scalars(select(MetricDefinition).where(MetricDefinition.recorded_at <= parse_as_of(as_of)).order_by(MetricDefinition.name))
        return [metrics.definition_view(row) for row in rows]


@router.post("/metrics", response_model=MetricDefinitionView, response_model_exclude_unset=True)
def define_metric(body: MetricDefinitionRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(metrics.define, body, p, as_of)


def financial_reader(db):
    from services.workspaces.capabilities import require_path
    from services.workspaces.runtime import resolved_settings
    require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
    require_path(resolved_settings(db, pinned=False, allow_archived=True), '/intel/portfolio')


def input_page(db, query, model, page, limit):
    financial_reader(db)
    if page.cutoff > now():
        raise HTTPException(422, 'Financial reads cannot use a future knowledge cutoff')
    result = page.finish(db, query, model, lambda row: row, limit)
    rows = result['items'] if page.paged else result
    states = metrics.revision_states(db, model, rows, page.cutoff)
    render = (lambda row: metrics.observation_view(row, db)) if model is MetricObservation else (lambda row: metrics.expectation_view(row, db))
    def project(row):
        return {**render(row), 'is_current': row.id not in states, 'successor_id': states.get(row.id)}
    return report_retention.visible_page(result, project)


@router.get("/observations", response_model=list[FinancialObservationView] | FinancialObservationPage, response_model_exclude_unset=True)
def observations(entity_id: str | None = Query(default=None, max_length=200), metric_id: str | None = Query(default=None, max_length=64),
        as_of: str | None = None, limit: int = Query(default=100, ge=1, le=500), current_only: bool = False,
        paged: bool = False, cursor: str | None = Query(default=None, max_length=1500), p: Principal = Depends(current_principal)):
    page = Page(resource='financial_observations', filters=[entity_id, metric_id, current_only], cutoff=parse_as_of(as_of),
        explicit_cutoff=as_of is not None, paged=paged, cursor=cursor)
    with SessionLocal() as db:
        cutoff = page.cutoff
        query = select(MetricObservation).where(MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff)
        if entity_id:
            query = query.where(MetricObservation.entity_id == entity_id)
        if metric_id:
            query = query.where(MetricObservation.metric_id == metric_id)
        if current_only:
            replaced = select(MetricObservation.supersedes_id).where(MetricObservation.supersedes_id.is_not(None),
                MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff)
            query = query.where(MetricObservation.id.not_in(replaced))
        return input_page(db, query, MetricObservation, page, limit)


@router.post("/observations", response_model=FinancialObservationView, response_model_exclude_unset=True)
def observe(body: FinancialObservationRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(metrics.observe, body, p, as_of)


@router.get("/expectations", response_model=list[ExpectationView] | ExpectationPage, response_model_exclude_unset=True)
def expectations(fund_id: str | None = Query(default=None, max_length=200), entity_id: str | None = Query(default=None, max_length=200),
        metric_id: str | None = Query(default=None, max_length=64),
        thesis_id: str | None = Query(default=None, max_length=200), as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), current_only: bool = False,
        paged: bool = False, cursor: str | None = Query(default=None, max_length=1500), p: Principal = Depends(current_principal)):
    page = Page(resource='financial_expectations', filters=[fund_id, entity_id, metric_id, thesis_id, current_only],
        cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None, paged=paged, cursor=cursor)
    with SessionLocal() as db:
        cutoff = page.cutoff
        query = select(ExpectationRevision).where(ExpectationRevision.recorded_at <= cutoff)
        for field, value in ((ExpectationRevision.fund_id, fund_id), (ExpectationRevision.entity_id, entity_id), (ExpectationRevision.thesis_id, thesis_id), (ExpectationRevision.metric_id, metric_id)):
            if value:
                query = query.where(field == value)
        if current_only:
            replaced = select(ExpectationRevision.previous_id).where(ExpectationRevision.previous_id.is_not(None), ExpectationRevision.recorded_at <= cutoff)
            query = query.where(ExpectationRevision.id.not_in(replaced))
        return input_page(db, query, ExpectationRevision, page, limit)


@router.post("/expectations", response_model=ExpectationView, response_model_exclude_unset=True)
def expect(body: ExpectationRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(metrics.expect, body, p, as_of)


@router.post("/comparisons", response_model=ComparisonView, response_model_exclude_unset=True)
def compare(body: ComparisonRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(metrics.compare, body, p, as_of)


@router.get("/comparisons", response_model=list[ComparisonView] | ComparisonPage, response_model_exclude_unset=True)
def comparisons(fund_id: str | None = Query(default=None, max_length=200), as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), paged: bool = False,
        cursor: str | None = Query(default=None, max_length=1500), p: Principal = Depends(current_principal)):
    page = Page(resource='financial_comparisons', filters=[fund_id], cutoff=parse_as_of(as_of),
        explicit_cutoff=as_of is not None, paged=paged, cursor=cursor)
    with SessionLocal() as db:
        financial_reader(db)
        if page.cutoff > now():
            raise HTTPException(422, 'Financial reads cannot use a future knowledge cutoff')
        query = select(ExpectationComparison)
        if fund_id:
            query = query.join(ExpectationRevision, ExpectationComparison.expectation_id == ExpectationRevision.id).where(ExpectationRevision.fund_id == fund_id)
        result = page.finish(db, query, ExpectationComparison, lambda row: row, limit)
        return report_retention.visible_page(result, lambda row: metrics.comparison_view(db, row, page.cutoff))


@router.get('/finding-financial-inputs')
def finding_financial_inputs(finding_id: str = Query(min_length=1, max_length=200),
        fund_id: str = Query(min_length=1, max_length=200), as_of: str | None = None,
        cursor: str | None = Query(default=None, max_length=1500), limit: int = Query(default=25, ge=1, le=50),
        p: Principal = Depends(current_principal)):
    from services.investments import finding_comparisons
    from services.investments.paging import Page
    page = Page(resource='finding_financial_inputs', filters=[finding_id, fund_id], cutoff=parse_as_of(as_of),
        explicit_cutoff=as_of is not None, paged=True, cursor=cursor)
    with SessionLocal() as db:
        return finding_comparisons.observations(db, finding_id, fund_id, page, limit)


@router.post('/finding-comparison/preview')
def finding_comparison_preview(body: FindingComparisonRequest, p: Principal = Depends(current_principal)):
    from services.investments import finding_comparisons
    with SessionLocal() as db:
        return finding_comparisons.preview(db, body.finding_id, body.fund_id, body.observation_id,
            body.expectation_id, p, body.knowledge_cutoff, body.fx_conversion)


@router.get('/finding-comparison')
def finding_comparison(finding_id: str = Query(min_length=1, max_length=200), fund_id: str = Query(min_length=1, max_length=200),
        observation_id: str = Query(min_length=1, max_length=200), expectation_id: str = Query(min_length=1, max_length=200),
        as_of: str | None = None, p: Principal = Depends(current_principal)):
    from services.investments import finding_comparisons
    with SessionLocal() as db:
        return finding_comparisons.preview(db, finding_id, fund_id, observation_id, expectation_id, p, parse_as_of(as_of))



def exact_input(db, model, identifier, cutoff, entity_id=None, fund_id=None):
    financial_reader(db)
    if cutoff > now():
        raise HTTPException(422, 'Financial reads cannot use a future knowledge cutoff')
    row = db.get(model, identifier)
    if (row is None or row.recorded_at > cutoff or (entity_id and row.entity_id != entity_id)
            or (model is MetricObservation and row.available_at > cutoff)
            or (model is ExpectationRevision and fund_id and row.fund_id != fund_id)):
        raise HTTPException(404, 'Selected financial input is unavailable in this context and cutoff')
    states = metrics.revision_states(db, model, [row], cutoff)
    result = metrics.observation_view(row, db) if model is MetricObservation else metrics.expectation_view(row, db)
    return {**result, 'is_current': row.id not in states, 'successor_id': states.get(row.id), 'knowledge_cutoff': cutoff}


@router.get("/observations/{identifier}", response_model=FinancialObservationView, response_model_exclude_unset=True)
def exact_observation(identifier: str, entity_id: str | None = Query(default=None, max_length=200),
        as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        return exact_input(db, MetricObservation, identifier, parse_as_of(as_of), entity_id)


@router.get("/expectations/{identifier}", response_model=ExpectationView, response_model_exclude_unset=True)
def exact_expectation(identifier: str, entity_id: str | None = Query(default=None, max_length=200),
        fund_id: str | None = Query(default=None, max_length=200), as_of: str | None = None,
        p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        return exact_input(db, ExpectationRevision, identifier, parse_as_of(as_of), entity_id, fund_id)
