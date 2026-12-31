"""Saved Directory addresses; legacy nouns never select domain defaults.

The old collection remains an array and detail routes keep their flat research
payload. Every panel comes from explicit configured record types. Capability
mapping covers these aliases before they reach the same scoped services.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from api.common import parse_as_of
from api.intel import entities, entity_research
from db.base import SessionLocal
from db.kg_models import Node
from services.auth import Principal, current_principal
from services.insights.products import signals
from services.insights.products.contracts import ledger
from services.workspaces import entities as entity_settings

router = APIRouter(prefix='/intel', tags=['Directory compatibility'])


@router.get('/labs')
def collection(as_of: str | None = None, kind: str | None = None, q: str = '',
        limit: int | None = Query(default=None, ge=1, le=1000), offset: int = Query(default=0, ge=0),
        p: Principal = Depends(current_principal)):
    page = entities.entities(as_of=as_of, kind=kind, q=q, limit=limit, offset=offset, p=p)
    with SessionLocal() as db:
        ids = [row['id'] for row in page['entities']]
        nodes = {row.id: row for row in db.scalars(select(Node).where(Node.id.in_(ids)))} if ids else {}
        return [{**row, 'tier': nodes[row['id']].tier, 'attrs': nodes[row['id']].attrs}
            for row in page['entities'] if row['id'] in nodes]


def panel_ids(db, at, section, kind):
    _, definitions = entity_settings.definitions(db)
    enabled = {item['id'] for item in definitions if (not kind or item['id'] == kind)
        and section in (item.get('research') or {}).get('sections', [])}
    if not enabled:
        raise HTTPException(404, 'This Directory panel is not explicitly configured')
    nodes = list(db.scalars(select(Node).where(Node.redirect_to.is_(None), Node.created_at <= at)))
    return {row['id'] for row in entity_settings.project_many(db, nodes, as_of=at)
        if row['kind'] in enabled and row['status'] != 'retired'}


@router.get('/labs/contracts')
def contracts(as_of: str | None = None, kind: str | None = None, p: Principal = Depends(current_principal)):
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        ids = panel_ids(db, at, 'contracts', kind)
        return [row for row in ledger(db, as_of=at) if row.get('lab') in ids]


@router.get('/labs/talent-flow')
def talent_flow(days: int = Query(default=90, ge=1, le=3650), as_of: str | None = None,
        kind: str | None = None, p: Principal = Depends(current_principal)):
    from datetime import timedelta
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        ids = panel_ids(db, at, 'talent', kind)
        matrix = signals.talent_matrix(db, at - timedelta(days=days), at)
        return {'since_days': days, 'matrix': {source: {target: count for target, count in targets.items() if target in ids}
            for source, targets in matrix.items() if source in ids}}


@router.get('/labs/{entity_id}/kpis')
def kpis(entity_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    return entity_research.research(entity_id, as_of=as_of, p=p)['kpis']


@router.get('/labs/{entity_id}/signals')
def entity_signals(entity_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    result = entity_research.research(entity_id, as_of=as_of, p=p)
    if result['talent'] is None:
        raise HTTPException(404, 'This Directory panel is not explicitly configured')
    return result['talent']


@router.get('/labs/{entity_id}')
@router.get('/people/{entity_id}')
def detail(entity_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    return entity_research.research(entity_id, as_of=as_of, p=p)
