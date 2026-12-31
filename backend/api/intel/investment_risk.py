"""Aligned historical return datasets with current use/report-export controls."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.investment_risk_models import RiskDataset, RiskDatasetAccess
from db.types import now
from services.auth import Principal, current_principal
from services.investments import access, reviews, risk
from services.investments.risk_contracts import PreviewRiskDataset, RiskAccessChange, SaveRiskDataset
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings

router = APIRouter(prefix='/intel/investments/risk-datasets', tags=['historical risk datasets'])


def mutate(fn, body, principal, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            value = fn(db, body, principal)
            db.commit()
            return reviews.json_value(value)
        except IntegrityError as exc:
            raise HTTPException(409, 'Dataset or source rights changed concurrently; reload before saving') from exc


@router.post('/preview')
def preview(body: PreviewRiskDataset, as_of: str | None = None, p: Principal = Depends(writer)):
    def action(db, body, principal):
        result = risk.preview(db, body, principal)
        return {key: value for key, value in result.items() if key != 'payload'}
    return mutate(action, body, p, as_of)


@router.post('')
def save(body: SaveRiskDataset, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(risk.save, body, p, as_of)


@router.get('')
def datasets(fund_id: str, as_of: str | None = None, cursor: str | None = None,
             limit: int = Query(default=50, ge=1, le=100), p: Principal = Depends(current_principal)):
    from services.investments.paging import Page
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        access.node(db, fund_id, 'fund')
        paging = Page(resource='risk_datasets', filters={'fund_id': fund_id}, cutoff=parse_as_of(as_of), explicit_cutoff=bool(as_of), paged=True, cursor=cursor)
        query = select(RiskDataset).where(RiskDataset.fund_id == fund_id)
        return reviews.json_value(paging.finish(db, query, RiskDataset, lambda row: risk.view(db, row, paging.cutoff), limit))


@router.get('/{identifier}')
def dataset(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        cutoff = min(parse_as_of(as_of), now())
        row = risk.get(db, identifier, cutoff)
        risk.source_check(db, row, cutoff)
        return reviews.json_value({**risk.view(db, row, cutoff), 'payload': row.payload})


@router.post('/{identifier}/access')
def change_access(identifier: str, body: RiskAccessChange, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(lambda db, body, principal: risk.change_access(db, identifier, body, principal), body, p, as_of)


@router.get('/{identifier}/access')
def access_history(identifier: str, as_of: str | None = None, cursor: str | None = None,
                   limit: int = Query(default=10, ge=1, le=100), p: Principal = Depends(current_principal)):
    from services.investments.paging import Page
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
        paging = Page(resource='risk_dataset_access', filters={'dataset_id': identifier}, cutoff=parse_as_of(as_of),
            explicit_cutoff=bool(as_of), paged=True, cursor=cursor)
        risk.get(db, identifier, paging.cutoff)
        query = select(RiskDatasetAccess).where(RiskDatasetAccess.dataset_revision_id == identifier)
        return reviews.json_value(paging.finish(db, query, RiskDatasetAccess,
            lambda row: {key: getattr(row, key) for key in ('id', 'revision', 'settings', 'authored_by', 'recorded_at')}, limit))
