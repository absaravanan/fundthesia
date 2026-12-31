"""Structured Monitoring and the accountable Portfolio review queue."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.investment_monitor_models import (
    EventObservation,
    MonitorDefinition,
    MonitorEvaluation,
    MonitorLifecycleEvent,
    MonitorOccurrence,
    MonitorOccurrenceReview,
    ResearchReviewItem,
    ResearchReviewItemEvent,
)
from db.types import now
from services.auth import Principal, current_principal
from services.investments import access, legacy_followups, monitoring, report_retention, workqueue
from services.investments.monitor_contracts import (
    EvaluateMonitorRequest,
    EventObservationRequest,
    LegacyFollowUpAssignment,
    MonitorLifecycleRequest,
    MonitorRequest,
    OccurrenceReviewRequest,
    ReviewItemEventRequest,
    ReviewItemRequest,
)
from services.investments.paging import Page


def require_portfolio():
    from services.workspaces.capabilities import require_path
    from services.workspaces.runtime import resolved_settings
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), "/intel/portfolio")


router = APIRouter(prefix="/intel/investments", tags=["investment monitoring"], dependencies=[Depends(require_portfolio)])


def mutate(fn, body, principal, as_of, *args, **kwargs):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, *args, body, principal, **kwargs)
            db.commit()
            return result
        except IntegrityError as exc:
            raise HTTPException(409, "Monitoring inputs changed concurrently; reload before saving") from exc


@router.post("/monitors/dry-run")
def dry_run(body: MonitorRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(monitoring.dry_run, body, p, as_of)


@router.post("/monitors")
def save(body: MonitorRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(monitoring.save, body, p, as_of)


@router.get("/monitors")
def monitors(fund_id: str | None = Query(default=None, max_length=200), as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), before: str | None = None,
        paged: bool = False, cursor: str | None = Query(default=None, max_length=1500), current_only: bool = False, include_history: bool = True,
        p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        page = Page(resource='monitors', filters=[fund_id, current_only], cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None,
            paged=paged, cursor=cursor, before=parse_as_of(before) if before else None)
        cutoff = page.cutoff
        query = select(MonitorDefinition).where(MonitorDefinition.recorded_at <= cutoff)
        if fund_id:
            query = query.where(MonitorDefinition.fund_id == fund_id)
        if current_only:
            replaced = select(MonitorDefinition.previous_id).where(MonitorDefinition.previous_id.is_not(None), MonitorDefinition.recorded_at <= cutoff)
            query = query.where(MonitorDefinition.id.not_in(replaced))
        if include_history:
            return page.finish(db, query, MonitorDefinition, lambda row: monitoring.view(db, row, cutoff, include_history=True), limit)
        result = page.finish(db, query, MonitorDefinition, lambda row: row, limit)
        rows = result['items'] if page.paged else result
        items = monitoring.compact_views(db, rows, cutoff)
        return {**result, 'items': items} if page.paged else items


@router.get("/monitors/{identifier}")
def monitor(identifier: str, as_of: str | None = None, include_history: bool = True, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        cutoff = parse_as_of(as_of)
        return monitoring.view(db, monitoring.get(db, identifier, cutoff), cutoff, include_history=include_history)


@router.get('/monitors/{identifier}/dry-run')
def historical_dry_run(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        return monitoring.historical_dry_run(db, identifier, parse_as_of(as_of))


@router.get('/monitors/{identifier}/lifecycle-events')
def lifecycle_events(identifier: str, as_of: str | None = None, cursor: str | None = Query(default=None, max_length=1500),
        limit: int = Query(default=25, ge=1, le=100), p: Principal = Depends(current_principal)):
    page = Page(resource='monitor_lifecycle_events', filters=[identifier], cutoff=parse_as_of(as_of),
        explicit_cutoff=as_of is not None, paged=True, cursor=cursor)
    with SessionLocal() as db:
        monitoring.get(db, identifier, page.cutoff)
        return page.finish(db, select(MonitorLifecycleEvent).where(MonitorLifecycleEvent.monitor_id == identifier),
            MonitorLifecycleEvent, monitoring.history_event_view, limit)


@router.post("/monitors/{identifier}/lifecycle")
def lifecycle(identifier: str, body: MonitorLifecycleRequest, as_of: str | None = None, include_history: bool = True, p: Principal = Depends(writer)):
    return mutate(monitoring.transition, body, p, as_of, identifier, include_history=include_history)


@router.post("/monitors/{identifier}/evaluate")
def evaluate(identifier: str, body: EvaluateMonitorRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(monitoring.evaluate, body, p, as_of, identifier)


@router.get("/monitors/{identifier}/evaluations")
def evaluations(identifier: str, as_of: str | None = None, limit: int = Query(default=50, ge=1, le=500),
        before: str | None = None, paged: bool = False, cursor: str | None = Query(default=None, max_length=1500), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        page = Page(resource='monitor_evaluations', filters=[identifier], cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None,
            paged=paged, cursor=cursor, before=parse_as_of(before) if before else None)
        cutoff = page.cutoff
        monitoring.get(db, identifier, cutoff)
        query = select(MonitorEvaluation).where(MonitorEvaluation.monitor_id == identifier, MonitorEvaluation.recorded_at <= cutoff)
        result = page.finish(db, query, MonitorEvaluation, lambda row: row, limit)
        return report_retention.visible_page(result, lambda row: monitoring.evaluation_view(db, row))


@router.get("/occurrences")
def occurrences(monitor_id: str | None = None, fund_id: str | None = None, as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), before: str | None = None, paged: bool = False,
        cursor: str | None = Query(default=None, max_length=1500), include_history: bool = True, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        page = Page(resource='monitor_occurrences', filters=[monitor_id, fund_id], cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None,
            paged=paged, cursor=cursor, before=parse_as_of(before) if before else None)
        cutoff = page.cutoff
        query = select(MonitorOccurrence).join(MonitorDefinition, MonitorOccurrence.monitor_id == MonitorDefinition.id).where(MonitorOccurrence.recorded_at <= cutoff)
        if monitor_id:
            query = query.where(MonitorOccurrence.monitor_id == monitor_id)
        if fund_id:
            query = query.where(MonitorDefinition.fund_id == fund_id)
        result = page.finish(db, query, MonitorOccurrence, lambda row: row, limit)
        return report_retention.visible_page(result, lambda row: monitoring.occurrence_view(db, row, cutoff, include_history=include_history))


@router.get('/occurrences/{identifier}/review-events')
def occurrence_review_events(identifier: str, as_of: str | None = None, cursor: str | None = Query(default=None, max_length=1500),
        limit: int = Query(default=25, ge=1, le=100), p: Principal = Depends(current_principal)):
    page = Page(resource='monitor_occurrence_review_events', filters=[identifier], cutoff=parse_as_of(as_of),
        explicit_cutoff=as_of is not None, paged=True, cursor=cursor)
    with SessionLocal() as db:
        occurrence = db.scalar(select(MonitorOccurrence).where(MonitorOccurrence.id == identifier,
            MonitorOccurrence.recorded_at <= page.cutoff))
        if occurrence is None:
            raise HTTPException(404, 'Occurrence not found')
        monitoring.get(db, occurrence.monitor_id, page.cutoff)
        monitoring.require_evaluation_sources(db, db.get(MonitorEvaluation, occurrence.evaluation_id))
        return page.finish(db, select(MonitorOccurrenceReview).where(MonitorOccurrenceReview.occurrence_id == identifier),
            MonitorOccurrenceReview, monitoring.history_event_view, limit)


@router.post("/occurrences/{identifier}/review")
def review_occurrence(identifier: str, body: OccurrenceReviewRequest, as_of: str | None = None, include_history: bool = True, p: Principal = Depends(writer)):
    return mutate(monitoring.review_occurrence, body, p, as_of, identifier, include_history=include_history)


@router.get('/occurrences/{identifier}/support')
def occurrence_support(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        return monitoring.occurrence_support(db, identifier, parse_as_of(as_of))


@router.post("/event-observations")
def record_event(body: EventObservationRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(monitoring.observe_event, body, p, as_of)


@router.get("/event-observations")
def event_observations(entity_id: str | None = None, as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), before: str | None = None, paged: bool = False,
        cursor: str | None = Query(default=None, max_length=1500), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        page = Page(resource='event_observations', filters=[entity_id], cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None,
            paged=paged, cursor=cursor, before=parse_as_of(before) if before else None)
        cutoff = page.cutoff
        query = select(EventObservation).where(EventObservation.recorded_at <= cutoff, EventObservation.effective_at <= cutoff)
        if entity_id:
            query = query.where(EventObservation.entity_id == entity_id)
        result = page.finish(db, query, EventObservation, lambda row: row, limit)
        return report_retention.visible_page(result, lambda row: monitoring.event_view(db, row))


@router.post("/review-items")
def create_item(body: ReviewItemRequest, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(workqueue.create, body, p, as_of)


@router.get("/review-items")
def review_items(fund_id: str | None = None, assignee_id: str | None = None, as_of: str | None = None,
        limit: int = Query(default=100, ge=1, le=500), before: str | None = None, paged: bool = False,
        cursor: str | None = Query(default=None, max_length=1500), status: Literal['open', 'resolved'] | None = None, include_history: bool = True,
        p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        page = Page(resource='research_review_items', filters=[fund_id, assignee_id, status], cutoff=parse_as_of(as_of), explicit_cutoff=as_of is not None,
            paged=paged, cursor=cursor, before=parse_as_of(before) if before else None)
        cutoff = page.cutoff
        if cutoff > now():
            raise HTTPException(422, "Review queue cannot use a future knowledge cutoff")
        query = select(ResearchReviewItem).where(ResearchReviewItem.recorded_at <= cutoff)
        if fund_id:
            query = query.where(ResearchReviewItem.fund_id == fund_id)
        if assignee_id:
            assigned = select(ResearchReviewItemEvent.values['assignee_id'].astext).where(ResearchReviewItemEvent.item_id == ResearchReviewItem.id,
                ResearchReviewItemEvent.action == 'assign', ResearchReviewItemEvent.recorded_at <= cutoff).order_by(
                ResearchReviewItemEvent.recorded_at.desc(), ResearchReviewItemEvent.id.desc()).limit(1).correlate(ResearchReviewItem).scalar_subquery()
            query = query.where(func.coalesce(assigned, ResearchReviewItem.assignee_id) == assignee_id)
        if status:
            latest_state = select(ResearchReviewItemEvent.action).where(ResearchReviewItemEvent.item_id == ResearchReviewItem.id,
                ResearchReviewItemEvent.action.in_(('resolve', 'reopen')), ResearchReviewItemEvent.recorded_at <= cutoff).order_by(
                ResearchReviewItemEvent.recorded_at.desc(), ResearchReviewItemEvent.id.desc()).limit(1).correlate(ResearchReviewItem).scalar_subquery()
            query = query.where(case((latest_state == 'resolve', 'resolved'), else_='open') == status)
        result = page.finish(db, query, ResearchReviewItem, lambda row: row, limit)
        if include_history:
            return report_retention.visible_page(result, lambda row: workqueue.project(db, row, cutoff))
        rows = result['items'] if paged else result
        states = workqueue.event_states(db, [row.id for row in rows], cutoff)
        return report_retention.visible_page(result,
            lambda row: workqueue.project(db, row, cutoff, include_history=False, event_state=states[row.id]))


@router.get("/review-items/{identifier}")
def review_item(identifier: str, as_of: str | None = None, include_history: bool = True, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        cutoff = parse_as_of(as_of)
        if cutoff > now():
            raise HTTPException(422, "Research follow-up cannot use a future knowledge cutoff")
        row = db.scalar(select(ResearchReviewItem).where(ResearchReviewItem.id == identifier, ResearchReviewItem.recorded_at <= cutoff))
        if row is None:
            raise HTTPException(404, "Research follow-up not found")
        return workqueue.project(db, row, cutoff, include_history=include_history)


@router.post("/review-items/{identifier}/events")
def transition_item(identifier: str, body: ReviewItemEventRequest, as_of: str | None = None, include_history: bool = True, p: Principal = Depends(writer)):
    return mutate(workqueue.transition, body, p, as_of, identifier, include_history=include_history)


@router.get('/legacy-follow-ups/{identifier}')
def legacy_follow_up(identifier: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    at = parse_as_of(as_of) if as_of else None
    if at and at > now():
        raise HTTPException(422, 'Legacy follow-up context cannot use a future cutoff')
    with SessionLocal() as db:
        return legacy_followups.selected(db, identifier, at)


@router.post('/legacy-follow-ups/{identifier}/assign')
def assign_legacy_follow_up(identifier: str, body: LegacyFollowUpAssignment,
        as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(legacy_followups.assign, body, p, as_of, identifier)


@router.get('/legacy-follow-ups/{identifier}/assignments')
def legacy_follow_up_assignments(identifier: str, as_of: str | None = None,
        cursor: str | None = Query(default=None, max_length=1500), limit: int = Query(default=10, ge=1, le=25),
        p: Principal = Depends(current_principal)):
    page = Page(resource='legacy_follow_up_assignments', filters=[identifier], cutoff=parse_as_of(as_of),
        explicit_cutoff=as_of is not None, paged=True, cursor=cursor)
    with SessionLocal() as db:
        legacy_followups.selected(db, identifier, page.cutoff)
        query = select(ResearchReviewItem).where(ResearchReviewItem.source_kind == 'legacy_follow_up',
            ResearchReviewItem.legacy_follow_up['source']['id'].astext == identifier)
        return page.finish(db, query, ResearchReviewItem, lambda row: {
            'id': row.id, 'title': row.title, 'fund_id': row.fund_id, 'visibility': row.visibility,
            'recorded_at': row.recorded_at, 'source_revision': row.legacy_follow_up['source_revision']}, limit)


@router.get('/review-items/{identifier}/history')
def review_item_history(identifier: str, as_of: str | None = None, cursor: str | None = Query(default=None, max_length=1500),
        limit: int = Query(default=25, ge=1, le=100), p: Principal = Depends(current_principal)):
    page = Page(resource='research_review_item_events', filters=[identifier], cutoff=parse_as_of(as_of),
        explicit_cutoff=as_of is not None, paged=True, cursor=cursor)
    with SessionLocal() as db:
        row = db.scalar(select(ResearchReviewItem).where(ResearchReviewItem.id == identifier,
            ResearchReviewItem.recorded_at <= page.cutoff))
        if row is None:
            raise HTTPException(404, 'Research follow-up not found')
        workqueue.require_sources(db, row)
        query = select(ResearchReviewItemEvent).where(ResearchReviewItemEvent.item_id == identifier)
        return page.finish(db, query, ResearchReviewItemEvent, workqueue.event_view, limit)
