"""Human research evaluation stays in the existing Quality & evaluation console."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.research_evaluation_models import ResearchEvaluationProtocol
from db.types import now
from services.auth import Principal
from services.auth.permissions import permission
from services.evals import research
from services.evals.research_contracts import RegisterResearchProtocol, ResearchLabel, ResearchMiss
from services.investments import access, reviews

router = APIRouter(prefix='/system/quality/research', tags=['research usefulness evaluation'])


@router.get('/references')
def references(p: Principal = Depends(permission('console:view_evals'))):
    from db.auth_models import User
    from db.kg_models import Node
    from db.session_models import WorkspaceMember
    with SessionLocal() as db:
        research.readable(db)
        nodes = list(db.scalars(select(Node).where(Node.redirect_to.is_(None)).order_by(Node.name, Node.id).limit(1000)))
        members = db.execute(select(WorkspaceMember, User).join(User, WorkspaceMember.user_id == User.user_id)
            .where(WorkspaceMember.role.in_(('analyst', 'operator', 'admin')), WorkspaceMember.read_only.is_(False), User.read_only.is_(False))
            .order_by(User.name, User.user_id)).all()
        return {'funds': [{'id': row.id, 'name': row.name} for row in nodes if row.kind == 'fund'],
            'subjects': [{'id': row.id, 'name': row.name, 'kind': row.kind} for row in nodes],
            'evaluators': [{'id': user.user_id, 'name': user.name or user.user_id} for _, user in members]}


def mutate(fn, body, principal, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, body, principal)
            db.commit()
            return reviews.json_value(result)
        except IntegrityError as exc:
            raise HTTPException(409, 'This protocol, cohort or label already has a retained revision; reload before continuing') from exc


@router.get('')
def protocols(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0, le=10000),
              as_of: str | None = None, p: Principal = Depends(permission('console:view_evals'))):
    with SessionLocal() as db:
        research.readable(db)
        rows = list(db.scalars(select(ResearchEvaluationProtocol).where(ResearchEvaluationProtocol.recorded_at <= min(parse_as_of(as_of), now()))
            .order_by(ResearchEvaluationProtocol.recorded_at.desc(), ResearchEvaluationProtocol.id.desc()).offset(offset).limit(limit + 1)))
        return reviews.json_value({'protocols': [research.protocol_view(row) for row in rows[:limit]],
            'next_offset': offset + limit if len(rows) > limit else None})


@router.get('/{identifier}')
def detail(identifier: str, as_of: str | None = None, p: Principal = Depends(permission('console:view_evals'))):
    with SessionLocal() as db:
        research.readable(db)
        return reviews.json_value(research.detail(db, identifier, min(parse_as_of(as_of), now())))


@router.post('')
def register(body: RegisterResearchProtocol, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(research.register, body, p, as_of)


@router.post('/{identifier}/freeze')
def freeze(identifier: str, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(research.freeze, identifier, p, as_of)


@router.post('/{identifier}/labels')
def label(identifier: str, body: ResearchLabel, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(lambda db, value, principal: research.save_label(db, identifier, value, principal), body, p, as_of)


@router.post('/{identifier}/misses')
def miss(identifier: str, body: ResearchMiss, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(lambda db, value, principal: research.save_label(db, identifier, value, principal, miss=True), body, p, as_of)


@router.post('/{identifier}/finalize')
def finalize(identifier: str, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(research.finalize, identifier, p, as_of)
