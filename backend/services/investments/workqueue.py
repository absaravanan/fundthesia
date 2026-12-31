"""Accountable research reviews, reconstructed from immutable assignment events."""
from datetime import timedelta
from urllib.parse import urlencode

from fastapi import HTTPException
from sqlalchemy import func, select

from db.investment_monitor_models import MonitorDefinition, ResearchReviewItem, ResearchReviewItemEvent
from db.investment_review_models import InvestmentSubmission, PublishedInvestmentReview
from db.kg_models import Node
from db.types import new_id, now, sha256
from infra.notifications import PRIVATE_FOLLOW_UP_BODY, notify
from infra.workspace import current_scope
from services.investments import access, metrics, reviews

PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def actor_retry(db, model, body, principal):
    digest = sha256(body.model_dump(mode="json"))
    previous = db.scalar(select(model).where(model.actor_id == principal.user_id, model.idempotency_key == body.idempotency_key))
    if previous and previous.request_hash != digest:
        raise HTTPException(409, "This request key was already used for a different transition")
    return previous, digest


def assert_assignee(db, assignee_id, visibility, principal):
    if visibility == "private" and assignee_id != principal.user_id:
        raise HTTPException(422, "A private follow-up must be assigned to you; use an explicitly shared item to assign another member")
    if reviews.active_member(db, assignee_id) is None:
        raise HTTPException(422, "Choose a current writable Analyst, Operator, or Admin as the assignee")


def item_events(db, item_id, cutoff=None):
    return list(db.scalars(select(ResearchReviewItemEvent).where(ResearchReviewItemEvent.item_id == item_id,
        ResearchReviewItemEvent.recorded_at <= (cutoff or now())).order_by(ResearchReviewItemEvent.recorded_at, ResearchReviewItemEvent.id)))


def event_view(event):
    return {key: getattr(event, key) for key in ('id', 'action', 'rationale', 'actor_id', 'recorded_at', 'values')}


def event_states(db, identifiers, cutoff):
    """At most five state events per parent; history text is fetched separately."""
    if not identifiers:
        return {}
    model = ResearchReviewItemEvent
    workspace = current_scope().workspace_id
    query = select(model).where(model.workspace_id == workspace, model.item_id.in_(identifiers), model.recorded_at <= cutoff,
        model.action.in_(('assign', 'reschedule', 'set_priority', 'resolve', 'reopen')))
    latest = list(db.scalars(query.distinct(model.item_id, model.action).order_by(model.item_id, model.action,
        model.recorded_at.desc(), model.id.desc())))
    states = {identifier: {'events': [], 'count': 0, 'identity': None} for identifier in identifiers}
    for row in latest:
        states[row.item_id]['events'].append(row)
    totals = db.execute(select(model.item_id, func.count(model.id), func.max(model.id)).where(
        model.workspace_id == workspace, model.item_id.in_(identifiers), model.recorded_at <= cutoff).group_by(model.item_id))
    for identifier, count, identity in totals:
        states[identifier].update(count=count, identity=identity)
    for item in states.values():
        item['events'].sort(key=lambda row: (row.recorded_at, row.id))
    return states


def require_sources(db, row):
    if row.visibility != "private":
        return
    from services.evidence.access import require_current_sources
    if len(row.evidence_ids or []) > 2000:
        raise HTTPException(404, "Private research follow-up source access cannot be established")
    for identifier in sorted(set(row.evidence_ids or [])):
        require_current_sources(db, access.evidence(db, identifier))


def project(db, row, cutoff=None, *, include_history=True, event_state=None):
    require_sources(db, row)
    cutoff = cutoff or now()
    if include_history:
        events = item_events(db, row.id, cutoff)
        revision = sha256([row.id, [event.id for event in events]])
        metadata = {}
    else:
        selected = event_state if event_state is not None else event_states(db, [row.id], cutoff)[row.id]
        events = selected['events']
        revision = sha256(['research-review-state/v2', row.id, selected['count'], selected['identity']])
        metadata = {'history_included': False, 'history_count': selected['count'], 'state_at': cutoff}
    state = {"assignee_id": row.assignee_id, "due_at": row.due_at, "priority": row.priority,
             "status": "open", "resolution": None, "resolution_id": None, "resolution_reason": None}
    for event in events:
        if event.action == "assign":
            state["assignee_id"] = event.values["assignee_id"]
        elif event.action == "reschedule":
            from datetime import datetime
            state["due_at"] = datetime.fromisoformat(event.values["due_at"])
        elif event.action == "set_priority":
            state["priority"] = event.values["priority"]
        elif event.action == "resolve":
            state.update(status="resolved", resolution=event.values["resolution"], resolution_id=event.values.get("resolution_id"), resolution_reason=event.rationale)
        elif event.action == "reopen":
            state.update(status="open", resolution=None, resolution_id=None, resolution_reason=None)
    fund = db.get(Node, row.fund_id)
    from db.auth_models import User
    person = db.get(User, state["assignee_id"])
    observation_check_id = None
    if row.source_kind == "assumption_observation":
        from db.investment_assumption_models import AssumptionObservationCheck
        observation_check_id = db.scalar(select(AssumptionObservationCheck.id).where(AssumptionObservationCheck.review_item_id == row.id,
            AssumptionObservationCheck.recorded_at <= cutoff).order_by(AssumptionObservationCheck.recorded_at).limit(1))
    return {"id": row.id, "fund_id": row.fund_id, "fund_name": fund.name if fund else row.fund_id,
        "title": row.title, "description": row.description, "owner_id": row.owner_id, "visibility": row.visibility,
        "source_kind": row.source_kind, "legacy_follow_up": row.legacy_follow_up, "finding_id": row.finding_id, "published_review_id": row.published_review_id,
        "observation_check_id": observation_check_id,
        "monitor_id": row.monitor_id, "occurrence_id": row.occurrence_id, "evidence_ids": row.evidence_ids,
        "recorded_at": row.recorded_at, "initial_assignee_id": row.assignee_id, "initial_due_at": row.due_at,
        "initial_priority": row.priority, **state, "overdue": state["status"] == "open" and state["due_at"] < cutoff,
        "assignee_name": person.name or person.user_id if person else state["assignee_id"],
        "assignee_active": reviews.active_member(db, state["assignee_id"]) is not None,
        "revision": revision, **metadata,
        "history": [event_view(event) for event in events] if include_history else []}


def create(db, body, principal):
    access.writer(db, principal, role="operator" if body.visibility == "workspace" else "analyst")
    access.node(db, body.fund_id, "fund")
    assert_assignee(db, body.assignee_id, body.visibility, principal)
    old, digest = metrics.retry(db, ResearchReviewItem, body, principal)
    if old:
        return project(db, old)
    for identifier in body.evidence_ids:
        access.evidence(db, identifier, shared=body.visibility == "workspace")
    if body.finding_id:
        from services.investments.economic import finding as eligible_finding
        finding = eligible_finding(db, body.finding_id, now(), shared=body.visibility == "workspace")
        if body.visibility == "workspace":
            for identifier in finding.evidence_ids or []:
                access.evidence(db, identifier, shared=True)
    if body.published_review_id:
        publication = db.get(PublishedInvestmentReview, body.published_review_id)
        if publication is None or publication.fund_id != body.fund_id or publication.published_at > now():
            raise HTTPException(422, "Select an approved workspace record for this fund")
    row = ResearchReviewItem(id=new_id("rri"), **body.model_dump(exclude={"idempotency_key", "visibility"}),
        visibility=body.visibility, owner_id=principal.user_id,
        source_kind="finding" if body.finding_id else "approved_research" if body.published_review_id else "manual",
        occurrence_id=None, monitor_id=None, generation_key=None, recorded_at=now(),
        idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, "investment_review_items")
    notify_assignment(db, row)
    return project(db, row)


def create_generated(db, monitor, evaluation, occurrence=None):
    generation_key = f"monitor:{occurrence.id}" if occurrence else f"monitor-coverage:{monitor.id}"
    existing = db.scalar(select(ResearchReviewItem).where(ResearchReviewItem.generation_key == generation_key))
    if existing:
        return existing
    shared = monitor.visibility == "workspace"
    # Private evaluations can only run in their owner's context. Shared monitor
    # assignments preserve the configured person even if access later expires;
    # the queue marks that assignment as needing reassignment, never inventing one.
    if not shared and current_scope().user_id != monitor.owner_id:
        raise PermissionError("Private monitoring cannot create another member's follow-up")
    title = monitor.title if occurrence else f"Review coverage: {monitor.title}"
    explanation = evaluation.result["explanation"]
    row = ResearchReviewItem(id=new_id("rri"), fund_id=monitor.fund_id, title=title,
        description=("Recorded data met the condition; inspect the evidence before confirming its investment implication. "
                     if occurrence else "The condition is overdue and coverage is incomplete. Missing information does not prove failure. ") + explanation,
        assignee_id=monitor.assignee_id, due_at=evaluation.recorded_at + timedelta(days=monitor.follow_up_days),
        priority=monitor.priority, source_kind="monitor" if occurrence else "coverage",
        finding_id=None, published_review_id=None, occurrence_id=occurrence.id if occurrence else None,
        monitor_id=monitor.id, evidence_ids=evaluation.result.get("evidence_ids", []),
        generation_key=generation_key, owner_id=monitor.owner_id, visibility=monitor.visibility,
        recorded_at=now(), idempotency_key=generation_key, request_hash=sha256(generation_key))
    reviews.marked_add(db, row, "investment_review_items")
    notify_assignment(db, row)
    return row


def notify_assignment(db, row):
    if reviews.active_member(db, row.assignee_id) is None:
        return
    notify("Research follow-up assigned", PRIVATE_FOLLOW_UP_BODY if row.visibility == "private" else row.title, kind="alert", user_id=row.assignee_id,
        source_kind="investment_review", source_ref=row.id, dedupe_key=f"investment-review-assigned:{row.id}",
        data={"links": [{"label": "Review assigned follow-up", "url": "/intel/book?" + urlencode({"fund": row.fund_id, "view": "reviews", "review_item_id": row.id})}]}, db=db)


def validate_resolution(db, row, body):
    if body.resolution == "no_action":
        if body.resolution_id is not None:
            raise HTTPException(422, "No-action resolutions have a rationale rather than a linked record")
        return
    if body.resolution == "published_decision":
        target = db.get(PublishedInvestmentReview, body.resolution_id)
        if target is None or target.kind != "decision" or target.fund_id != row.fund_id:
            raise HTTPException(422, "Choose an approved workspace decision for this fund")
    elif body.resolution == "approved_submission":
        target = db.get(InvestmentSubmission, body.resolution_id)
        if row.visibility == "workspace" or target is None or target.decision_id is None or target.fund_id != row.fund_id or reviews.state(db, target) != "approved":
            raise HTTPException(422, "Private resolution requires an accessible approved decision submission for this fund")
    elif body.resolution == "follow_up":
        from services.investments import monitoring
        from services.workspaces.capabilities import require_path
        from services.workspaces.runtime import resolved_settings
        require_path(resolved_settings(db), "/intel/watch")
        target = db.get(MonitorDefinition, body.resolution_id)
        if target is None or target.fund_id != row.fund_id or (row.visibility == "workspace" and target.visibility != "workspace"):
            raise HTTPException(422, "Select a permitted monitor for this fund and audience")
        if monitoring.lifecycle(db, target)["state"] != "active":
            raise HTTPException(422, "The follow-up monitor must be active")


def transition(db, item_id, body, principal, *, include_history=True):
    row = db.scalar(select(ResearchReviewItem).where(ResearchReviewItem.id == item_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Research follow-up not found")
    current = project(db, row, include_history=False)
    needs_operator = row.visibility == "workspace" and (principal.user_id != current["assignee_id"] or body.action in ("assign", "set_priority"))
    access.writer(db, principal, role="operator" if needs_operator else "analyst")
    old, digest = actor_retry(db, ResearchReviewItemEvent, body, principal)
    if old:
        if old.item_id != row.id:
            raise HTTPException(409, "Request key belongs to another follow-up")
        return project(db, row, include_history=include_history)
    if current["revision"] != body.expected_revision and project(db, row)["revision"] != body.expected_revision:
        raise HTTPException(409, "This assignment changed; reload before saving")
    if body.action == "resolve":
        if current["status"] != "open":
            raise HTTPException(409, "This follow-up has already been resolved")
        validate_resolution(db, row, body)
    elif body.action == "reopen":
        if current["status"] != "resolved":
            raise HTTPException(409, "Only resolved follow-ups can be reopened")
    elif current["status"] != "open":
        raise HTTPException(409, "Reopen this follow-up before changing its assignment")
    if body.action == "assign":
        assert_assignee(db, body.assignee_id, row.visibility, principal)
    values = body.model_dump(mode="json", exclude={"action", "rationale", "expected_revision", "idempotency_key"}, exclude_none=True)
    event = ResearchReviewItemEvent(id=new_id("rrie"), item_id=row.id, action=body.action,
        rationale=body.rationale, values=values, actor_id=principal.user_id, visibility=row.visibility,
        owner_id=row.owner_id, recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(event)
    db.flush()
    if body.action == "assign":
        notify("Research follow-up reassigned", PRIVATE_FOLLOW_UP_BODY if row.visibility == "private" else row.title, kind="alert", user_id=body.assignee_id,
            source_kind="investment_review", source_ref=row.id, dedupe_key=f"investment-review-reassigned:{event.id}",
            data={"links": [{"label": "Review follow-up", "url": "/intel/book?" + urlencode({"fund": row.fund_id, "view": "reviews", "review_item_id": row.id})}]}, db=db)
    return project(db, row, include_history=include_history)
