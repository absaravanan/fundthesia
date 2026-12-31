"""Private investment assumptions, decisions, and independent review selections."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.investment_review_models import InvestmentReviewEvent, InvestmentSubmission, PublishedInvestmentReview
from services.auth import Principal, current_principal
from services.investments import access, report_retention, reviews
from services.investments.paging import Page
from services.investments.review_contracts import (
    AssumptionRequest,
    DecisionRequest,
    ReviewerGrantRequest,
    ReviewEventRequest,
    SubmissionSelection,
    SubmitRequest,
)

router = APIRouter(prefix="/intel/investments", tags=["investment reviews"])


def mutate(fn, body, principal, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, body, principal)
            db.commit()
            return result
        except IntegrityError as exc:
            raise HTTPException(409, "This investment record changed concurrently; reload before saving") from exc


@router.get("/reviewers")
def reviewers(p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        return reviews.reviewers(db, p)


@router.get("/references")
def references(as_of: str | None = None, p: Principal = Depends(current_principal)):
    from db.kg_models import Node
    from services.workspaces.runtime import resolved_settings
    with SessionLocal() as db:
        at = parse_as_of(as_of)
        enabled = {view["capability"] for view in resolved_settings(db, allow_archived=True)["views"] if view["enabled"]}
        rows = list(db.scalars(select(Node).where(Node.redirect_to.is_(None), Node.created_at <= at)
            .order_by(Node.kind, Node.name).limit(3000)))
        from db.auth_models import User
        from db.session_models import WorkspaceMember
        from infra.workspace import current_scope
        members = db.execute(select(WorkspaceMember, User).join(User, WorkspaceMember.user_id == User.user_id)
            .where(WorkspaceMember.workspace_id == current_scope().workspace_id)).all()
        return {"funds": [{"id": row.id, "name": row.name} for row in rows if row.kind == "fund"],
                "instruments": [{"id": row.id, "name": row.name, "ticker": (row.attrs or {}).get("ticker")} for row in rows if row.kind == "instrument"],
                "subjects": [{"id": row.id, "name": row.name, "kind": row.kind} for row in rows if row.kind not in ("fund", "thesis")],
                "assignees": [{"id": user.user_id, "name": user.name or user.user_id} for member, user in members
                    if not member.read_only and not user.read_only and member.role in ("analyst", "operator", "admin")],
                "theses": [{"id": row.id, "name": row.name} for row in rows if row.kind == "thesis" and "theses" in enabled]}


@router.post("/reviewers/grants")
def grant_reviewer(body: ReviewerGrantRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(reviews.grant_reviewer, body, p, as_of)


@router.post("/assumptions")
def save_assumption(body: AssumptionRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(reviews.save_assumption, body, p, as_of)


@router.post("/decisions")
def save_decision(body: DecisionRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(reviews.save_decision, body, p, as_of)


@router.get("/revisions")
def revisions(kind: Literal["assumption", "decision"], fund_id: str | None = Query(default=None, max_length=200),
        thesis_id: str | None = Query(default=None, max_length=200), instrument_id: str | None = Query(default=None, max_length=200),
        as_of: str | None = None, limit: int = Query(default=100, ge=1, le=500), current_only: bool = False,
        record_id: str | None = Query(default=None, max_length=200), paged: bool = False,
        cursor: str | None = Query(default=None, max_length=1500), p: Principal = Depends(current_principal)):
    model = reviews.MODELS[kind]
    page = Page(resource='private_investment_revisions', filters=[kind, fund_id, thesis_id, instrument_id, current_only, record_id],
        cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None, paged=paged, cursor=cursor)
    with SessionLocal() as db:
        query = select(model)
        if fund_id:
            query = query.where(model.fund_id == fund_id)
        if thesis_id:
            query = query.where(model.thesis_id == thesis_id)
        if instrument_id and kind == "decision":
            query = query.where(model.instrument_id == instrument_id)
        if record_id:
            query = query.where(model.record_id == record_id)
        if current_only:
            replaced = select(model.previous_id).where(model.previous_id.is_not(None), model.recorded_at <= page.cutoff)
            query = query.where(model.id.not_in(replaced))
        return report_retention.visible_page(page.finish(db, query, model, lambda row: row, limit), lambda row: reviews.revision_view(db, row))


@router.get("/revisions/{kind}/{revision_id}")
def revision(kind: Literal["assumption", "decision"], revision_id: str, as_of: str | None = None,
        p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        row = db.get(reviews.MODELS[kind], revision_id)
        if row is None or row.recorded_at > parse_as_of(as_of):
            raise HTTPException(404, "Private investment revision not found")
        return reviews.revision_view(db, row)


@router.post("/review-preview")
def preview(body: SubmissionSelection, as_of: str | None = None, p: Principal = Depends(writer)):
    access.live(as_of)
    with SessionLocal() as db:
        return reviews.preview(db, body, p)


@router.post("/submissions")
def submit(body: SubmitRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(reviews.submit, body, p, as_of)


@router.get("/submissions")
def submissions(fund_id: str | None = Query(default=None, max_length=200), as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), kind: Literal['assumption', 'decision'] | None = None,
        thesis_id: str | None = Query(default=None, max_length=200), instrument_id: str | None = Query(default=None, max_length=200),
        paged: bool = False, cursor: str | None = Query(default=None, max_length=1500), include_history: bool = True,
        p: Principal = Depends(current_principal)):
    page = Page(resource='investment_submissions', filters=[fund_id, kind, thesis_id, instrument_id],
        cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None, paged=paged, cursor=cursor)
    with SessionLocal() as db:
        query = select(InvestmentSubmission)
        if fund_id:
            query = query.where(InvestmentSubmission.fund_id == fund_id)
        if kind:
            query = query.where((InvestmentSubmission.assumption_id if kind == 'assumption' else InvestmentSubmission.decision_id).is_not(None))
        for field, value in [('thesis_id', thesis_id), ('instrument_id', instrument_id)]:
            if value:
                query = query.where(InvestmentSubmission.payload[field].astext == value)
        result = page.finish(db, query, InvestmentSubmission, lambda row: row, limit)
        rows = result['items'] if page.paged else result
        items = ([reviews.submission_view(db, row, p, page.cutoff) for row in rows] if include_history
            else reviews.compact_submissions(db, rows, p, page.cutoff))
        return {**result, 'items': items} if page.paged else items


@router.get("/submissions/{submission_id}")
def submission(submission_id: str, as_of: str | None = None, include_history: bool = True, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        row = db.get(InvestmentSubmission, submission_id)
        cutoff = parse_as_of(as_of)
        if row is None or row.recorded_at > cutoff:
            raise HTTPException(404, "Investment review submission not found")
        return reviews.submission_view(db, row, p, cutoff) if include_history else reviews.compact_submissions(db, [row], p, cutoff)[0]


@router.get('/submissions/{submission_id}/events')
def submission_events(submission_id: str, as_of: str | None = None,
        limit: int = Query(default=25, ge=1, le=100), cursor: str | None = Query(default=None, max_length=1500),
        p: Principal = Depends(current_principal)):
    page = Page(resource='investment_submission_events', filters=[submission_id], cutoff=parse_as_of(as_of),
        explicit_cutoff=as_of is not None, paged=True, cursor=cursor)
    with SessionLocal() as db:
        row = db.get(InvestmentSubmission, submission_id)
        if row is None or row.recorded_at > page.cutoff:
            raise HTTPException(404, 'Investment review submission not found')
        return page.finish(db, select(InvestmentReviewEvent).where(InvestmentReviewEvent.submission_id == row.id),
            InvestmentReviewEvent, reviews.event_view, limit)


@router.post("/submissions/{submission_id}/events")
def review(submission_id: str, body: ReviewEventRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(lambda db, request, actor: reviews.review(db, submission_id, request, actor), body, p, as_of)


@router.get("/published-reviews")
def published(kind: Literal["assumption", "decision"] | None = None, fund_id: str | None = Query(default=None, max_length=200),
        thesis_id: str | None = Query(default=None, max_length=200), instrument_id: str | None = Query(default=None, max_length=200),
        as_of: str | None = None, limit: int = Query(default=100, ge=1, le=500), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        query = select(PublishedInvestmentReview).where(PublishedInvestmentReview.published_at <= parse_as_of(as_of))
        for field, value in ((PublishedInvestmentReview.kind, kind), (PublishedInvestmentReview.fund_id, fund_id)):
            if value:
                query = query.where(field == value)
        if thesis_id:
            query = query.where(PublishedInvestmentReview.payload["thesis_id"].astext == thesis_id)
        if instrument_id:
            query = query.where(PublishedInvestmentReview.payload["instrument_id"].astext == instrument_id)
        rows = db.scalars(query.order_by(PublishedInvestmentReview.published_at.desc()).limit(limit))
        return [{"id": row.id, "record_id": row.record_id, "kind": row.kind, "fund_id": row.fund_id,
                 "payload": row.payload, "evidence": row.evidence_snapshot, "authored_by": row.authored_by,
                 "approved_by": row.approved_by, "published_at": row.published_at} for row in rows]


@router.get('/published-reviews/{identifier}')
def published_review(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    from db.types import now
    from services.portfolio.read_models import require_reader
    cutoff = parse_as_of(as_of)
    if cutoff > now():
        raise HTTPException(422, 'Approved research cannot use a future knowledge cutoff')
    with SessionLocal() as db:
        row = db.scalar(select(PublishedInvestmentReview).where(PublishedInvestmentReview.id == identifier,
            PublishedInvestmentReview.published_at <= cutoff))
        if row is None:
            raise HTTPException(404, 'Approved research is unavailable at this cutoff')
        require_reader(db, row.fund_id)
        current = db.scalar(select(PublishedInvestmentReview.id).where(PublishedInvestmentReview.record_id == row.record_id,
            PublishedInvestmentReview.kind == row.kind, PublishedInvestmentReview.fund_id == row.fund_id,
            PublishedInvestmentReview.published_at <= cutoff).order_by(PublishedInvestmentReview.published_at.desc(),
                PublishedInvestmentReview.id.desc()).limit(1))
        return {'id': row.id, 'record_id': row.record_id, 'kind': row.kind, 'fund_id': row.fund_id,
            'payload': row.payload, 'evidence': row.evidence_snapshot, 'authored_by': row.authored_by,
            'approved_by': row.approved_by, 'published_at': row.published_at,
            'is_current': current == row.id, 'current_publication_id': current, 'knowledge_cutoff': cutoff}
