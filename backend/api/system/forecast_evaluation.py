"""Prospective prediction evaluation uses separate frozen datasets in Quality & evaluation."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from api.common import parse_as_of, writer
from api.system.research_evaluation import mutate
from db.base import SessionLocal
from db.forecast_evaluation_models import ForecastEvaluationProtocol
from db.types import now
from services.auth import Principal
from services.auth.permissions import permission
from services.evals import forecast, research
from services.evals.forecast_contracts import RegisterForecastProtocol
from services.investments import reviews

router = APIRouter(prefix='/system/quality/forecasts', tags=['prospective forecast evaluation'])


@router.get('')
def protocols(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0, le=10000),
              as_of: str | None = None, p: Principal = Depends(permission('console:view_evals'))):
    with SessionLocal() as db:
        research.readable(db)
        rows = list(db.scalars(select(ForecastEvaluationProtocol).where(ForecastEvaluationProtocol.recorded_at <= min(parse_as_of(as_of), now()))
            .order_by(ForecastEvaluationProtocol.recorded_at.desc(), ForecastEvaluationProtocol.id.desc()).offset(offset).limit(limit + 1)))
        return reviews.json_value({'protocols': [forecast.view(row) for row in rows[:limit]],
            'next_offset': offset + limit if len(rows) > limit else None})


@router.get('/{identifier}')
def detail(identifier: str, as_of: str | None = None, p: Principal = Depends(permission('console:view_evals'))):
    with SessionLocal() as db:
        research.readable(db)
        return reviews.json_value(forecast.detail(db, identifier, min(parse_as_of(as_of), now())))


@router.post('')
def register(body: RegisterForecastProtocol, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(forecast.register, body, p, as_of)


@router.post('/{identifier}/freeze')
def freeze(identifier: str, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(forecast.freeze, identifier, p, as_of)


@router.post('/{identifier}/finalize')
def finalize(identifier: str, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(forecast.finalize, identifier, p, as_of)
