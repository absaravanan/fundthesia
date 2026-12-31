"""Provider-reported performance import, explicit benchmark settings and qualified reads."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.investment_performance_models import (
    FundBenchmarkRevision,
    PerformanceImport,
    PerformanceProviderRevision,
    PerformanceRecord,
)
from db.types import now
from services.auth import Principal, current_principal
from services.auth.permissions import permissions
from services.investments import access, performance, report_retention, reviews
from services.investments.paging import Page
from services.investments.performance_contracts import (
    AcceptPerformanceImport,
    PerformanceImportRequest,
    SaveFundBenchmark,
    SavePerformanceProvider,
)
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings

router = APIRouter(prefix='/intel/investments/performance', tags=['imported official performance'])


def source_reader(principal):
    if not principal.at_least('operator') or 'console:view_connectors' not in permissions(principal):
        raise HTTPException(403, 'Source import details require Operator or Admin source-console access')


def readable(db):
    require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')


def mutate(fn, body, principal, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, body, principal)
            db.commit()
            return reviews.json_value(result)
        except IntegrityError as exc:
            raise HTTPException(409, 'Performance configuration, report identity or correction changed concurrently; reload before continuing') from exc


@router.get('/benchmark')
def benchmark(fund_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        readable(db)
        access.node(db, fund_id, 'fund')
        row = performance.latest(db, FundBenchmarkRevision, 'fund_id', fund_id, parse_as_of(as_of))
        return reviews.json_value(performance.configuration_view(row)) if row else None


@router.post('/benchmark')
def save_benchmark(body: SaveFundBenchmark, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(performance.save_benchmark, body, p, as_of)


@router.get('/providers')
def providers(as_of: str | None = None, p: Principal = Depends(current_principal)):
    source_reader(p)
    with SessionLocal() as db:
        readable(db)
        rows = db.scalars(select(PerformanceProviderRevision).where(PerformanceProviderRevision.recorded_at <= min(parse_as_of(as_of), now()))
            .order_by(PerformanceProviderRevision.recorded_at.desc(), PerformanceProviderRevision.id.desc()).limit(500))
        current = {}
        for row in rows:
            current.setdefault(row.provider_code, performance.configuration_view(row))
        return reviews.json_value(list(current.values()))


@router.post('/providers')
def save_provider(body: SavePerformanceProvider, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(performance.save_provider, body, p, as_of)


@router.post('/imports')
def stage(body: PerformanceImportRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(performance.stage, body, p, as_of)


@router.get('/imports')
def imports(fund_id: str, as_of: str | None = None, limit: int = Query(default=25, ge=1, le=100),
        paged: bool = False, cursor: str | None = Query(default=None, max_length=1500),
        provider_code: str | None = Query(default=None, max_length=64), p: Principal = Depends(current_principal)):
    source_reader(p)
    cutoff = parse_as_of(as_of)
    page = Page(resource='performance_imports', filters=[fund_id, provider_code], cutoff=cutoff if paged else min(cutoff, now()),
        explicit_cutoff=as_of is not None, paged=paged, cursor=cursor)
    with SessionLocal() as db:
        readable(db)
        query = select(PerformanceImport).where(PerformanceImport.fund_id == fund_id)
        if provider_code:
            query = query.where(PerformanceImport.provider_revision_id.in_(select(PerformanceProviderRevision.id)
                .where(PerformanceProviderRevision.provider_code == provider_code)))
        result = page.finish(db, query, PerformanceImport, lambda row: row, limit)
        return reviews.json_value(report_retention.visible_page(result, lambda row: performance.import_view(db, row, page.cutoff)))


@router.post('/imports/{identifier}/accept')
def accept(identifier: str, body: AcceptPerformanceImport, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(lambda db, body, principal: performance.accept(db, identifier, body, principal), body, p, as_of)


@router.get('/records')
def records(fund_id: str, as_of: str | None = None, limit: int = Query(default=100, ge=1, le=200),
        paged: bool = False, cursor: str | None = Query(default=None, max_length=1500), p: Principal = Depends(current_principal)):
    cutoff = parse_as_of(as_of)
    page = Page(resource='performance_records', filters=[fund_id], cutoff=cutoff if paged else min(cutoff, now()),
        explicit_cutoff=as_of is not None, paged=paged, cursor=cursor)
    with SessionLocal() as db:
        readable(db)
        query = select(PerformanceRecord).where(PerformanceRecord.fund_id == fund_id)
        result = page.finish(db, query, PerformanceRecord, lambda row: row, limit)
        def choice(row):
            performance.record(db, row.id, page.cutoff)
            return {'id': row.id, 'title': row.inputs['title'], 'recorded_at': row.recorded_at, 'previous_id': row.previous_id,
                'source_name': row.inputs['provider']['settings']['name'], 'sample_inputs': row.inputs['sample_inputs'],
                'start': row.inputs['periods'][0]['start'], 'end': row.inputs['periods'][-1]['end'], 'currency': row.inputs['metadata']['conventions']['currency']}
        return reviews.json_value(report_retention.visible_page(result, choice))


@router.get('/records/{identifier}')
def record(identifier: str, start: date | None = None, end: date | None = None, as_of: str | None = None,
        fund_id: str | None = None, p: Principal = Depends(current_principal)):
    if start and end and end <= start:
        raise HTTPException(422, 'Performance end valuation date must follow the start')
    with SessionLocal() as db:
        readable(db)
        cutoff = min(parse_as_of(as_of), now())
        selected = performance.record(db, identifier, cutoff)
        if fund_id and selected.fund_id != fund_id:
            raise HTTPException(404, 'Accepted performance record is unavailable for this fund')
        selected_start = start or date.fromisoformat(selected.inputs['periods'][0]['start'])
        selected_end = end or date.fromisoformat(selected.inputs['periods'][-1]['end'])
        if selected_end <= selected_start:
            raise HTTPException(422, 'Performance end valuation date must follow the start')
        return reviews.json_value(performance.view(db, selected, cutoff, selected_start, selected_end))


@router.get('/records/{identifier}/source')
def source(identifier: str, as_of: str | None = None, fund_id: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        readable(db)
        row = performance.record(db, identifier, parse_as_of(as_of))
        if fund_id and row.fund_id != fund_id:
            raise HTTPException(404, 'Accepted performance record is unavailable for this fund')
        return Response(performance.source_bytes(db, row), media_type='text/csv; charset=utf-8',
            headers={'Content-Disposition': f'attachment; filename="performance-{row.id}.csv"'})
