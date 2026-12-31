"""Economic relationship revisions and fund-specific relevance, separate from findings."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.investment_assumption_models import AssumptionObservationCheck
from db.investment_relevance_models import EconomicRelationship, FundFindingAssessment, FundFindingImpact
from services.auth import Principal, current_principal
from services.investments import access, economic, fund_relevance, report_retention, reviews
from services.investments.assumption_contracts import AssumptionCheckRequest
from services.investments.paging import Page
from services.investments.relevance_contracts import (
    EconomicRelationshipRequest,
    FreezeRelevanceRequest,
    FundAssessmentRequest,
    RelevancePolicyRequest,
)

router = APIRouter(prefix="/intel/investments", tags=["fund relevance"])


@router.get('/forecast-evaluation-context')
def forecast_context(finding_id: str = Query(min_length=1, max_length=200), fund_id: str = Query(min_length=1, max_length=200),
        as_of: str | None = None, p: Principal = Depends(current_principal)):
    from services.investments.forecast_context import context
    with SessionLocal() as db:
        return reviews.json_value(context(db, finding_id, fund_id, p, parse_as_of(as_of)))


@router.post("/assumption-checks")
def check_assumption(body: AssumptionCheckRequest, as_of: str | None = None, include_review_history: bool = True, p: Principal = Depends(writer)):
    from services.investments.assumption_checks import check
    return mutate(lambda db, body, principal: check(db, body, principal, include_review_history=include_review_history), body, p, as_of)


@router.get("/assumption-checks")
def assumption_checks(published_assumption_id: str | None = None, fund_id: str | None = None, as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), paged: bool = False,
        cursor: str | None = Query(default=None, max_length=1500), visibility: Literal['private', 'workspace'] | None = None,
        include_review_history: bool = True, p: Principal = Depends(current_principal)):
    from services.investments.assumption_checks import view
    page = Page(resource='assumption_observation_checks', filters=[published_assumption_id, fund_id, visibility],
        cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None, paged=paged, cursor=cursor)
    with SessionLocal() as db:
        cutoff = page.cutoff
        query = select(AssumptionObservationCheck).where(AssumptionObservationCheck.recorded_at <= cutoff)
        if published_assumption_id:
            query = query.where(AssumptionObservationCheck.published_assumption_id == published_assumption_id)
        if fund_id:
            query = query.where(AssumptionObservationCheck.fund_id == fund_id)
        if visibility:
            query = query.where(AssumptionObservationCheck.visibility == visibility)
        result = page.finish(db, query, AssumptionObservationCheck, lambda row: row, limit)
        return reviews.json_value(report_retention.visible_page(result,
            lambda row: view(db, row, cutoff, include_review_history=include_review_history)))


@router.get("/assumption-checks/{identifier}")
def assumption_check(identifier: str, as_of: str | None = None, include_review_history: bool = True, p: Principal = Depends(current_principal)):
    from services.investments.assumption_checks import view
    with SessionLocal() as db:
        cutoff = parse_as_of(as_of)
        row = db.scalar(select(AssumptionObservationCheck).where(AssumptionObservationCheck.id == identifier, AssumptionObservationCheck.recorded_at <= cutoff))
        if row is None:
            raise HTTPException(404, "Observation check not found at this cutoff")
        return reviews.json_value(view(db, row, cutoff, include_review_history=include_review_history))


@router.get("/assumption-review")
def assumption_review(fund_id: str | None = None, thesis_id: str | None = None, include_private: bool = False,
        as_of: str | None = None, p: Principal = Depends(current_principal)):
    from services.investments.assumption_reviews import projection
    from services.workspaces.capabilities import require_path
    from services.workspaces.runtime import resolved_settings
    with SessionLocal() as db:
        if thesis_id:
            require_path(resolved_settings(db, allow_archived=True), "/intel/theses")
            access.node(db, thesis_id, "thesis")
        return reviews.json_value(projection(db, parse_as_of(as_of), fund_id=fund_id, thesis_id=thesis_id, include_private=include_private))


def mutate(fn, body, principal, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, body, principal)
            db.commit()
            return reviews.json_value(result)
        except IntegrityError as exc:
            raise HTTPException(409, "Fund research changed concurrently; reload before saving") from exc


@router.post("/relationships")
def save_relationship(body: EconomicRelationshipRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(economic.save_relationship, body, p, as_of)


@router.get("/relationships")
def relationships(subject_id: str | None = None, instrument_id: str | None = None, as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        cutoff = parse_as_of(as_of)
        query = select(EconomicRelationship).where(EconomicRelationship.recorded_at <= cutoff)
        if subject_id:
            query = query.where(EconomicRelationship.subject_id == subject_id)
        if instrument_id:
            query = query.where(EconomicRelationship.instrument_id == instrument_id)
        return report_retention.visible(db.scalars(query.order_by(EconomicRelationship.recorded_at.desc()).limit(limit)),
            lambda row: economic.relationship_view(db, row, cutoff))


@router.post("/fund-assessments")
def save_assessment(body: FundAssessmentRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(economic.save_assessment, body, p, as_of)


@router.get("/fund-assessments")
def assessments(fund_id: str | None = None, finding_id: str | None = None, as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        cutoff = parse_as_of(as_of)
        query = select(FundFindingAssessment).where(FundFindingAssessment.recorded_at <= cutoff)
        if fund_id:
            query = query.where(FundFindingAssessment.fund_id == fund_id)
        if finding_id:
            query = query.where(FundFindingAssessment.finding_id == finding_id)
        return report_retention.visible(db.scalars(query.order_by(FundFindingAssessment.recorded_at.desc()).limit(limit)),
            lambda row: economic.assessment_view(db, row, cutoff))


@router.get("/relevance-policy")
def policy(fund_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        access.node(db, fund_id, "fund")
        return reviews.json_value(economic.policy_view(economic.current_policy(db, fund_id, parse_as_of(as_of))))


@router.post("/relevance-policy")
def save_policy(body: RelevancePolicyRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(economic.save_policy, body, p, as_of)


@router.get("/fund-relevance")
def relevance(fund_id: str, finding_id: str, snapshot_id: str | None = None, include_private: bool = False,
        as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        ctx = fund_relevance.context(db, fund_id, parse_as_of(as_of), snapshot_id=snapshot_id, shared=not include_private)
        return fund_relevance.compute(db, finding_id, ctx)


@router.post("/fund-relevance/freeze")
def freeze(body: FreezeRelevanceRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(fund_relevance.freeze, body, p, as_of)


@router.get("/fund-relevance/history")
def history(fund_id: str, finding_id: str | None = None, as_of: str | None = None,
        limit: int = Query(default=50, ge=1, le=500), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        query = select(FundFindingImpact).where(FundFindingImpact.fund_id == fund_id, FundFindingImpact.recorded_at <= parse_as_of(as_of))
        if finding_id:
            query = query.where(FundFindingImpact.finding_id == finding_id)
        return report_retention.visible(db.scalars(query.order_by(FundFindingImpact.recorded_at.desc()).limit(limit)),
            lambda row: fund_relevance.impact_view(db, row))
