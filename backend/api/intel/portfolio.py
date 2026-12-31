"""Reconciled portfolio imports and historical snapshots."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from api.common import operator, parse_as_of
from db.base import SessionLocal
from db.investment_models import PortfolioImport, PortfolioSnapshot
from services.auth import Principal, current_principal
from services.investments.contracts import (
    AcceptPortfolioImport,
    PortfolioContextView,
    PortfolioImportRequest,
    PortfolioImportView,
    PortfolioSnapshotSummary,
    PortfolioSnapshotView,
)
from services.portfolio import import_jobs, imports, read_models

router = APIRouter(prefix="/intel/portfolio", tags=["portfolio"])


class GenerateFundResearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fund_id: str = Field(min_length=1, max_length=200)
    finding_id: str = Field(min_length=1, max_length=200)
    snapshot_id: str | None = Field(default=None, max_length=200)


@router.get('/research')
def fund_research(fund_id: str, as_of: str | None = None, snapshot_id: str | None = None,
        limit: int = Query(default=10, ge=1, le=30),
        p: Principal = Depends(current_principal)):
    from datetime import timedelta

    from sqlalchemy import select

    from db.insight_models import Insight
    from db.investment_relevance_models import FundFindingImpact
    from services.investments import fund_relevance, llm_relevance
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        read_models.require_reader(db, fund_id)
        if not llm_relevance.enabled(db):
            return {'enabled': False, 'items': [], 'reason': 'LLM fund research is not enabled for this workspace.'}
        ctx = fund_relevance.context(db, fund_id, at, snapshot_id=snapshot_id, shared=True)
        rows = list(db.scalars(select(Insight).where(Insight.status.in_(['verified', 'caveated', 'published']),
            Insight.available_at <= at, Insight.available_at > at - timedelta(days=90))
            .order_by(Insight.available_at.desc(), Insight.id).limit(limit * 3)))
        assessed_ids = list(db.scalars(select(FundFindingImpact.finding_id).where(
            FundFindingImpact.fund_id == fund_id, FundFindingImpact.recorded_at <= at,
            FundFindingImpact.visibility == 'workspace',
            FundFindingImpact.result['rule_version'].astext == llm_relevance.VERSION)
            .order_by(FundFindingImpact.recorded_at.desc()).limit(100)))
        identifiers = list(dict.fromkeys([*assessed_ids, *(row.id for row in rows)]))
        results = []
        for identifier in identifiers:
            try:
                result = llm_relevance.retained(db, identifier, ctx)
            except HTTPException as exc:
                if exc.status_code in (404, 422):
                    continue
                raise
            results.append(result)
            if len(results) >= limit:
                break
        return {'enabled': True, 'items': results, 'snapshot_id': ctx['snapshot'].id if ctx['snapshot'] else None,
            'can_generate': not as_of and not p.read_only and p.at_least('operator'),
            'scope': 'Previously assessed findings, then recent eligible findings; limited to this page. Pending is not a relevance rejection.'}


@router.post('/research/generate')
async def generate_fund_research(body: GenerateFundResearch, as_of: str | None = None,
        p: Principal = Depends(operator)):
    live_only(as_of, None, None)
    from services.investments.llm_relevance import generate
    return await generate(body.fund_id, body.finding_id, p, snapshot_id=body.snapshot_id, shared=True)


@router.get('/funds')
def funds(q: str = Query(default='', max_length=200), as_of: str | None = None,
        p: Principal = Depends(current_principal)):
    from sqlalchemy import select

    from db.kg_models import Node
    from services.workspaces.capabilities import require_tool
    from services.workspaces.entities import project
    require_tool('portfolio')
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        query = select(Node).where(Node.kind == 'fund', Node.redirect_to.is_(None), Node.created_at <= at)
        if q.strip():
            query = query.where(Node.name.ilike('%' + q.strip() + '%'))
        rows = list(db.scalars(query.order_by(Node.name, Node.id).limit(201)))
        for row in rows:
            read_models.require_reader(db, row.id)
        return {'funds': [{'id': row.id, 'name': project(db, row, as_of=as_of)['name']} for row in rows[:200]], 'more_available': len(rows) > 200}


@router.get('/summary')
def portfolio_summary(fund_id: str = Query(min_length=1, max_length=200), snapshot_id: str | None = None,
        as_of: str | None = None, effective_at: str | None = None, knowledge_cutoff: str | None = None,
        p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        return read_models.summary(db, fund_id, p, parse_as_of(knowledge_cutoff or as_of),
            effective_at=parse_as_of(effective_at or as_of) if effective_at or as_of else None,
            snapshot_id=snapshot_id, historical=bool(as_of or effective_at or knowledge_cutoff))


@router.get('/snapshot-history')
def snapshot_history(fund_id: str = Query(min_length=1, max_length=200), as_of: str | None = None,
        effective_at: str | None = None, knowledge_cutoff: str | None = None, cursor: str | None = None,
        limit: int = Query(default=10, ge=1, le=25), p: Principal = Depends(current_principal)):
    from services.investments.paging import Page
    at = parse_as_of(effective_at) if effective_at else None
    page = Page(resource='accepted_snapshot_history', filters={'fund_id': fund_id, 'effective_at': at.isoformat() if at else None},
        cutoff=parse_as_of(knowledge_cutoff or as_of), explicit_cutoff=bool(knowledge_cutoff or as_of), paged=True, cursor=cursor)
    with SessionLocal() as db:
        return read_models.history(db, fund_id, page, limit, effective_at=at)


@router.get('/snapshots/{snapshot_id}/positions')
def snapshot_positions(snapshot_id: str, fund_id: str = Query(min_length=1, max_length=200),
        as_of: str | None = None, effective_at: str | None = None, knowledge_cutoff: str | None = None,
        sort: Literal['weight', 'instrument'] = 'weight', direction: Literal['asc', 'desc'] = 'desc',
        query: str = Query(default='', max_length=200), asset_class: str | None = Query(default=None, max_length=100),
        cursor: str | None = None, limit: int = Query(default=50, ge=1, le=100), p: Principal = Depends(current_principal)):
    from services.investments.paging import Page
    at = parse_as_of(effective_at) if effective_at else None
    page = Page(resource='accepted_positions', filters={'fund_id': fund_id, 'snapshot_id': snapshot_id, 'sort': sort,
        'direction': direction, 'query': query, 'asset_class': asset_class, 'effective_at': at.isoformat() if at else None},
        cutoff=parse_as_of(knowledge_cutoff or as_of), explicit_cutoff=bool(knowledge_cutoff or as_of), paged=True, cursor=cursor)
    with SessionLocal() as db:
        return read_models.positions(db, fund_id, snapshot_id, page, limit, sort=sort, direction=direction,
            query=query, asset_class=asset_class, effective_at=at)


def live_only(as_of, effective_at, knowledge_cutoff):
    if as_of or effective_at or knowledge_cutoff:
        raise HTTPException(409, "Historical views are read-only; return to live before importing")


@router.get("/context", response_model=PortfolioContextView)
def portfolio_context(fund_id: str = Query(min_length=1, max_length=200), as_of: str | None = None,
        effective_at: str | None = None, knowledge_cutoff: str | None = None,
        include_imports: bool = True,
        p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        return imports.context(db, fund_id, p, effective_at=parse_as_of(effective_at or as_of),
            knowledge_cutoff=parse_as_of(knowledge_cutoff or as_of),
            historical=bool(as_of or effective_at or knowledge_cutoff), include_imports=include_imports)


@router.post('/import-jobs', status_code=202)
async def queue_import(body: PortfolioImportRequest, as_of: str | None = None, effective_at: str | None = None,
        knowledge_cutoff: str | None = None, p: Principal = Depends(operator)):
    live_only(as_of, effective_at, knowledge_cutoff)
    return await import_jobs.launch(body, p)


@router.get('/import-jobs/{identifier}')
def import_job(identifier: str, as_of: str | None = None, effective_at: str | None = None,
        knowledge_cutoff: str | None = None, p: Principal = Depends(operator)):
    live_only(as_of, effective_at, knowledge_cutoff)
    with SessionLocal() as db:
        return import_jobs.output(import_jobs.task(db, identifier, p))


@router.post('/import-jobs/{identifier}/cancel')
def cancel_import_job(identifier: str, as_of: str | None = None, effective_at: str | None = None,
        knowledge_cutoff: str | None = None, p: Principal = Depends(operator)):
    live_only(as_of, effective_at, knowledge_cutoff)
    from services.background import runner
    with SessionLocal() as db:
        import_jobs.task(db, identifier, p)
    return {'cancelled': runner.cancel(identifier)}


@router.post('/import-jobs/{identifier}/retry-dispatch', status_code=202)
async def retry_import_dispatch(identifier: str, as_of: str | None = None, effective_at: str | None = None,
        knowledge_cutoff: str | None = None, p: Principal = Depends(operator)):
    live_only(as_of, effective_at, knowledge_cutoff)
    return await import_jobs.retry_dispatch(identifier, p)


@router.post('/import-jobs/{identifier}/recover-interrupted', status_code=202)
async def recover_import(identifier: str, as_of: str | None = None, effective_at: str | None = None,
        knowledge_cutoff: str | None = None, p: Principal = Depends(operator)):
    live_only(as_of, effective_at, knowledge_cutoff)
    return await import_jobs.recover_interrupted(identifier, p)


@router.post('/import-jobs/{identifier}/finalize-cancellation')
def finalize_import_cancellation(identifier: str, as_of: str | None = None, effective_at: str | None = None,
        knowledge_cutoff: str | None = None, p: Principal = Depends(operator)):
    live_only(as_of, effective_at, knowledge_cutoff)
    return import_jobs.finalize_cancellation(identifier, p)


@router.get('/imports')
def import_history(fund_id: str = Query(min_length=1, max_length=200), as_of: str | None = None, cursor: str | None = None,
        limit: int = Query(default=10, ge=1, le=25), p: Principal = Depends(operator)):
    from sqlalchemy import select

    from services.investments.paging import Page
    with SessionLocal() as db:
        import_jobs.authorize(db, p)
        imports.require_fund(db, fund_id)
        page = Page(resource='portfolio_imports', filters={'fund_id': fund_id}, cutoff=parse_as_of(as_of),
            explicit_cutoff=bool(as_of), paged=True, cursor=cursor)
        return page.finish(db, select(PortfolioImport).where(PortfolioImport.fund_id == fund_id), PortfolioImport,
            lambda row: imports.import_view(db, row, cutoff=page.cutoff, details=False).model_dump(mode='json'), limit)


@router.post("/imports", response_model=PortfolioImportView)
def stage_import(body: PortfolioImportRequest, as_of: str | None = None, effective_at: str | None = None,
        knowledge_cutoff: str | None = None, p: Principal = Depends(operator)):
    live_only(as_of, effective_at, knowledge_cutoff)
    with SessionLocal() as db:
        result = imports.stage(db, body, p)
        db.commit()
        return result


@router.get("/imports/{import_id}", response_model=PortfolioImportView)
def import_preview(import_id: str, as_of: str | None = None, paged: bool = False,
        position_offset: int = Query(default=0, ge=0, le=10000), issue_offset: int = Query(default=0, ge=0, le=10000),
        limit: int = Query(default=100, ge=1, le=100), p: Principal = Depends(operator)):
    imports.require_importer(p)
    with SessionLocal() as db:
        import_jobs.authorize(db, p)
        row = db.get(PortfolioImport, import_id)
        cutoff = parse_as_of(as_of)
        if row is None or row.recorded_at > cutoff:
            raise HTTPException(404, "Portfolio import not found")
        return imports.import_view(db, row, cutoff=cutoff, page=(position_offset, issue_offset, limit) if paged else None)


@router.post("/imports/{import_id}/accept", response_model=PortfolioSnapshotView | PortfolioSnapshotSummary)
def accept_import(import_id: str, body: AcceptPortfolioImport, as_of: str | None = None,
        effective_at: str | None = None, knowledge_cutoff: str | None = None, compact: bool = False,
        p: Principal = Depends(operator)):
    live_only(as_of, effective_at, knowledge_cutoff)
    with SessionLocal() as db:
        result = imports.accept(db, import_id, body.expected_revision, p, compact=compact)
        db.commit()
        return result


@router.get("/snapshots", response_model=list[PortfolioSnapshotView])
def snapshots(fund_id: str = Query(min_length=1, max_length=200), as_of: str | None = None,
        effective_at: str | None = None, knowledge_cutoff: str | None = None,
        limit: int = Query(default=25, ge=1, le=100), p: Principal = Depends(current_principal)):
    from sqlalchemy import select
    with SessionLocal() as db:
        imports.require_fund(db, fund_id)
        at, cutoff = parse_as_of(effective_at or as_of), parse_as_of(knowledge_cutoff or as_of)
        rows = db.scalars(select(PortfolioSnapshot).where(PortfolioSnapshot.fund_id == fund_id,
            PortfolioSnapshot.effective_at <= at, PortfolioSnapshot.recorded_at <= cutoff)
            .order_by(PortfolioSnapshot.effective_at.desc(), PortfolioSnapshot.recorded_at.desc()).limit(limit))
        return [imports.snapshot_view(db, row, knowledge_cutoff=cutoff) for row in rows]
