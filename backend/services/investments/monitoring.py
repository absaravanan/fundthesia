"""Versioned monitoring with deterministic evaluation and human-reviewed occurrences."""
from datetime import timedelta
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import select

from db.investment_monitor_models import (
    EventObservation,
    MonitorDefinition,
    MonitorEvaluation,
    MonitorLifecycleEvent,
    MonitorOccurrence,
    MonitorOccurrenceReview,
)
from db.types import new_id, now, sha256
from services.investments import access, conditions, metrics, monitor_policy, workqueue


def authority(db, principal, visibility="private"):
    access.writer(db, principal, capability_path="/intel/watch", role="operator" if visibility == "workspace" else "analyst")
    access.writer(db, principal)


def get(db, identifier, cutoff=None, *, lock=False):
    query = select(MonitorDefinition).where(MonitorDefinition.id == identifier,
        MonitorDefinition.recorded_at <= (cutoff or now()))
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "Monitor not found")
    return row


def history_event_view(event):
    return {key: getattr(event, key) for key in ('id', 'action', 'rationale', 'actor_id', 'recorded_at')}


def lifecycle(db, row, cutoff=None, *, include_history=False):
    query = select(MonitorLifecycleEvent).where(MonitorLifecycleEvent.monitor_id == row.id,
        MonitorLifecycleEvent.recorded_at <= (cutoff or now()))
    latest = db.scalar(query.order_by(MonitorLifecycleEvent.recorded_at.desc(), MonitorLifecycleEvent.id.desc()).limit(1))
    resumed = db.scalar(query.where(MonitorLifecycleEvent.action.in_(('resume', 'rearm'))).order_by(
        MonitorLifecycleEvent.recorded_at.desc(), MonitorLifecycleEvent.id.desc()).limit(1))
    state = ('active' if latest.action in ('resume', 'rearm') else 'paused' if latest.action == 'pause' else 'archived') if latest else row.initial_state
    successor = db.scalar(select(MonitorDefinition.id).where(MonitorDefinition.previous_id == row.id,
        MonitorDefinition.recorded_at <= (cutoff or now())))
    events = list(db.scalars(query.order_by(MonitorLifecycleEvent.recorded_at, MonitorLifecycleEvent.id))) if include_history else []
    revision = sha256([row.id, [event.id for event in events], successor]) if include_history else sha256(
        ['monitor-lifecycle/v2', row.id, latest.id if latest else None, successor])
    return {"state": "superseded" if successor else state, "successor_id": successor,
        "resumed_after": resumed.recorded_at if resumed else None, "epoch": resumed.id if resumed else row.id,
        "revision": revision, "history": [history_event_view(event) for event in events]}


_UNLOADED = object()


def view(db, row, cutoff=None, *, include_history=True, projected_state=None, current_state=None,
        latest_evaluation=_UNLOADED, owner_active=None):
    state = projected_state if projected_state is not None else lifecycle(db, row, cutoff, include_history=include_history)
    latest = (db.scalar(select(MonitorEvaluation).where(MonitorEvaluation.monitor_id == row.id,
        MonitorEvaluation.recorded_at <= (cutoff or now())).order_by(MonitorEvaluation.recorded_at.desc(), MonitorEvaluation.id.desc()).limit(1))
        if latest_evaluation is _UNLOADED else latest_evaluation)
    from db.auth_models import User
    person = db.get(User, row.assignee_id)
    latest_view, unavailable = None, False
    if latest:
        try:
            latest_view = evaluation_view(db, latest)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            unavailable = True
    try:
        description = conditions.describe(db, conditions.CONDITION.validate_python(row.condition))
    except HTTPException:
        description = "Some configured records are unavailable; inspect the definition before evaluating."
    return {key: getattr(row, key) for key in ("id", "record_id", "previous_id", "fund_id", "assignee_id", "title",
        "condition", "visibility", "owner_id", "due_at", "max_source_age_days", "cadence_minutes", "priority", "follow_up_days", "recorded_at")} | {
        **state, "history_included": include_history, "description": description, "assignee_name": (person.name or person.user_id) if person else row.assignee_id,
        "latest_evaluation": latest_view, "latest_evaluation_unavailable": unavailable,
        'schedule': schedule_view(db, row, state['state'], latest, current_state=current_state, owner_active=owner_active)}


def lifecycle_states(db, rows, cutoff):
    """Three scoped queries; at most two selected lifecycle events per parent."""
    if not rows:
        return {}
    identifiers = [row.id for row in rows]
    query = select(MonitorLifecycleEvent).where(MonitorLifecycleEvent.monitor_id.in_(identifiers),
        MonitorLifecycleEvent.recorded_at <= cutoff)
    ordered = (MonitorLifecycleEvent.monitor_id, MonitorLifecycleEvent.recorded_at.desc(), MonitorLifecycleEvent.id.desc())
    latest = {event.monitor_id: event for event in db.scalars(query.distinct(MonitorLifecycleEvent.monitor_id).order_by(*ordered))}
    resumed = {event.monitor_id: event for event in db.scalars(query.where(MonitorLifecycleEvent.action.in_(('resume', 'rearm')))
        .distinct(MonitorLifecycleEvent.monitor_id).order_by(*ordered))}
    successors = dict(db.execute(select(MonitorDefinition.previous_id, MonitorDefinition.id).where(
        MonitorDefinition.previous_id.in_(identifiers), MonitorDefinition.recorded_at <= cutoff)).all())
    result = {}
    for row in rows:
        event, resume, successor = latest.get(row.id), resumed.get(row.id), successors.get(row.id)
        state = ('active' if event.action in ('resume', 'rearm') else 'paused' if event.action == 'pause' else 'archived') if event else row.initial_state
        result[row.id] = {'state': 'superseded' if successor else state, 'successor_id': successor,
            'resumed_after': resume.recorded_at if resume else None, 'epoch': resume.id if resume else row.id,
            'revision': sha256(['monitor-lifecycle/v2', row.id, event.id if event else None, successor]), 'history': []}
    return result


def compact_views(db, rows, cutoff):
    if not rows:
        return []
    from db.auth_models import User
    from db.investment_metric_models import MetricDefinition
    from db.investment_review_models import PublishedInvestmentReview
    from db.kg_models import Node
    from db.session_models import WorkspaceMember
    from infra.workspace import current_scope
    identifiers = [row.id for row in rows]
    selected = lifecycle_states(db, rows, cutoff)
    current = lifecycle_states(db, rows, now())
    latest = {evaluation.monitor_id: evaluation for evaluation in db.scalars(select(MonitorEvaluation).where(
        MonitorEvaluation.monitor_id.in_(identifiers), MonitorEvaluation.recorded_at <= cutoff)
        .distinct(MonitorEvaluation.monitor_id).order_by(MonitorEvaluation.monitor_id,
            MonitorEvaluation.recorded_at.desc(), MonitorEvaluation.id.desc()))}
    owners = {row.owner_id for row in rows if row.visibility == 'private'}
    active = set(db.scalars(select(WorkspaceMember.user_id).join(User, User.user_id == WorkspaceMember.user_id).where(
        WorkspaceMember.workspace_id == current_scope().workspace_id, WorkspaceMember.user_id.in_(owners),
        WorkspaceMember.read_only.is_(False), User.read_only.is_(False), WorkspaceMember.role.in_(('analyst', 'operator', 'admin'))))) if owners else set()
    nodes, metrics_, assumptions = set(), set(), set()
    for row in rows:
        pending = [conditions.CONDITION.validate_python(row.condition)]
        while pending:
            condition = pending.pop()
            if isinstance(condition, conditions.GroupCondition):
                pending.extend(condition.conditions)
            elif isinstance(condition, conditions.ThesisCondition):
                assumptions.add(condition.published_assumption_id)
            elif isinstance(condition, conditions.EventCondition):
                nodes.add(condition.entity_id)
            else:
                nodes.add(condition.metric.entity_id)
                metrics_.add(condition.metric.metric_id)
    # Hold strong references until rendering finishes so scoped Session.get
    # reuses these authorized identity-map records rather than querying per row.
    _references = list(db.scalars(select(User).where(User.user_id.in_({row.assignee_id for row in rows}))))
    for model, ids in ((Node, nodes), (MetricDefinition, metrics_), (PublishedInvestmentReview, assumptions)):
        if ids:
            _references.extend(db.scalars(select(model).where(model.id.in_(ids))))
    return [view(db, row, cutoff, include_history=False, projected_state=selected[row.id],
        current_state=current[row.id]['state'], latest_evaluation=latest.get(row.id), owner_active=row.owner_id in active) for row in rows]


def schedule_view(db, row, state, latest, *, current_state=None, owner_active=None):
    """A cadence target and current opt-in status, not a promise of worker health."""
    from db.workspace_models import Workspace
    from infra.workspace import current_scope
    from services.investments.reviews import active_member
    from services.workspaces.capabilities import require_path
    from services.workspaces.runtime import resolved_settings
    if 'investment_automation_current' not in db.info:
        workspace = db.get(Workspace, current_scope().workspace_id)
        settings = resolved_settings(db, pinned=False, allow_archived=True)
        enabled = bool(workspace and workspace.status == 'active' and workspace.runtime_ready
            and 'investments.maintenance' in settings['runtime']['periodic_tasks'])
        try:
            require_path(settings, '/intel/watch')
            require_path(settings, '/intel/portfolio')
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            enabled = False
        db.info['investment_automation_current'] = enabled
    enabled = db.info['investment_automation_current']
    reason = 'enabled' if enabled else 'workspace_automation_disabled'
    if row.visibility == 'private' and (not owner_active if owner_active is not None else active_member(db, row.owner_id) is None):
        enabled, reason = False, 'owner_unavailable'
    current_state = current_state if current_state is not None else lifecycle(db, row)['state']
    if current_state != 'active':
        enabled, reason = False, current_state
    minimum = monitor_policy.limits(db, snapshot=True)['minimum_interval_minutes'] or 0
    effective_cadence = max(row.cadence_minutes, minimum)
    cadence_at = ((latest.recorded_at if latest else row.recorded_at) +
        (timedelta(minutes=effective_cadence) if latest else timedelta())) if state == 'active' else None
    return {'automatic_checks_enabled_current': enabled, 'reason': reason, 'cadence_due_at': cadence_at,
        'lifecycle_current': current_state, 'sweep_interval_minutes': 2,
        'effective_cadence_minutes': effective_cadence, 'minimum_interval_minutes': minimum,
        'basis': 'Current workspace opt-in and lifecycle; cadence target belongs to the selected view and is not a worker execution guarantee'}


def save(db, body, principal):
    authority(db, principal, body.visibility)
    access.node(db, body.fund_id, "fund")
    workqueue.assert_assignee(db, body.assignee_id, body.visibility, principal)
    existing, digest = metrics.retry(db, MonitorDefinition, body, principal)
    if existing:
        return view(db, existing)
    conditions.validate(db, body.condition, body.fund_id)
    previous = get(db, body.previous_id, lock=True) if body.previous_id else None
    initial = "active"
    if previous:
        if previous.owner_id != principal.user_id:
            raise HTTPException(403, "Only the monitor author can revise its definition")
        if (previous.fund_id, previous.visibility) != (body.fund_id, body.visibility):
            raise HTTPException(422, "A revision must retain the fund and audience; create a separate monitor to change them")
        state = lifecycle(db, previous)["state"]
        if state == "superseded":
            raise HTTPException(409, "Revise the current definition")
        initial = "active" if state == "active" else "paused"
    monitor_policy.definition(db, body, principal.user_id, adds_active=initial == "active" and previous is None)
    row = MonitorDefinition(id=new_id("mon"), record_id=previous.record_id if previous else new_id("mnr"),
        **body.model_dump(exclude={"condition", "idempotency_key"}), condition=body.condition.model_dump(mode="json"),
        initial_state=initial, recorded_at=now(), owner_id=principal.user_id,
        idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(row)
    db.flush()
    return view(db, row)


def transition(db, identifier, body, principal, *, include_history=True):
    row = get(db, identifier, lock=True)
    authority(db, principal, row.visibility)
    existing, digest = workqueue.actor_retry(db, MonitorLifecycleEvent, body, principal)
    if existing:
        if existing.monitor_id != row.id:
            raise HTTPException(409, "Request key belongs to a different monitor")
        return view(db, row, include_history=include_history)
    current = lifecycle(db, row)
    if current["revision"] != body.expected_revision and lifecycle(db, row, include_history=True)["revision"] != body.expected_revision:
        raise HTTPException(409, "The monitor changed; reload before saving")
    if current["state"] == "superseded":
        raise HTTPException(409, "Use the current monitor revision")
    if body.action == "pause" and current["state"] != "active":
        raise HTTPException(409, "Only active monitors can be paused")
    if body.action == "resume" and current["state"] not in ("paused", "archived"):
        raise HTTPException(409, "Only paused or archived monitors can be resumed")
    if body.action == "rearm" and current["state"] != "active":
        raise HTTPException(409, "Resume the monitor before rearming it")
    if body.action == "archive" and current["state"] == "archived":
        raise HTTPException(409, "The monitor is already archived")
    if body.action == "resume":
        monitor_policy.resume(db, row)
    db.add(MonitorLifecycleEvent(id=new_id("mle"), monitor_id=row.id, action=body.action,
        rationale=body.rationale, actor_id=principal.user_id, owner_id=row.owner_id, visibility=row.visibility,
        recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest))
    db.flush()
    return view(db, row, include_history=include_history)


def dry_run(db, body, principal):
    authority(db, principal, body.visibility)
    monitor_policy.definition(db, body, principal.user_id, adds_active=False)
    access.node(db, body.fund_id, "fund")
    workqueue.assert_assignee(db, body.assignee_id, body.visibility, principal)
    conditions.validate(db, body.condition, body.fund_id)
    cutoff = now()
    return {"knowledge_cutoff": cutoff, "persisted": False, "result": conditions.evaluate(db, body.condition,
        body.fund_id, cutoff, body.max_source_age_days, shared=body.visibility == "workspace")}


def historical_dry_run(db, identifier, cutoff):
    if cutoff > now():
        raise HTTPException(422, 'A historical rule test cannot use a future knowledge cutoff')
    row = get(db, identifier, cutoff)
    state = lifecycle(db, row, cutoff)
    result = conditions.evaluate(db, conditions.CONDITION.validate_python(row.condition), row.fund_id, cutoff,
        row.max_source_age_days, shared=row.visibility == 'workspace', resumed_after=state['resumed_after'])
    # Historical copies cannot bypass a source's current access boundary.
    if any(conditions.source(db, eid, now(), 36500, shared=row.visibility == 'workspace') is None for eid in result['evidence_ids']):
        result = conditions.outcome('unknown', 'source_access_unavailable',
            'Some historical supporting sources are no longer accessible. No condition result is inferred from unavailable evidence.')
    return {'monitor_id': row.id, 'definition_recorded_at': row.recorded_at, 'knowledge_cutoff': cutoff,
        'lifecycle_at_cutoff': state['state'], 'active_at_cutoff': state['state'] == 'active',
        'persisted': False, 'occurrences_created': False, 'result': result,
        'simulation_hash': sha256([row.id, cutoff, result]),
        'qualification': "Read-only test using today's deterministic evaluator over a definition and inputs retained by this cutoff. This is not a replay of a saved evaluation; no evaluation, occurrence, follow-up or notification is saved."}


def require_evaluation_sources(db, row):
    """Frozen private results retain today's source boundary, including unknown inputs."""
    if row is None:
        raise HTTPException(404, "Monitor evaluation is unavailable")
    if row.visibility != "private":
        return
    from db.investment_metric_models import MetricObservation
    from db.investment_review_models import PublishedInvestmentReview
    from services.evidence.access import require_current_sources
    identifiers = set(row.result.get('input_ids') or [])
    evidence = set(row.result.get('evidence_ids') or [])
    if len(identifiers) > 2000 or len(evidence) > 2000:
        raise HTTPException(404, "Private monitor source access cannot be established")
    found = set()
    for model in (MetricObservation, EventObservation, PublishedInvestmentReview):
        inputs = db.scalars(select(model).where(model.id.in_(identifiers))) if identifiers else []
        for item in inputs:
            found.add(item.id)
            # Approved publications retain their explicit shared lifecycle.
            if model is not PublishedInvestmentReview:
                evidence.add(item.evidence_id)
    if found != identifiers or len(evidence) > 2000:
        raise HTTPException(404, "Private monitor inputs are unavailable")
    for identifier in sorted(evidence):
        require_current_sources(db, access.evidence(db, identifier))


def evaluation_view(db, row):
    require_evaluation_sources(db, row)
    return {key: getattr(row, key) for key in ("id", "monitor_id", "knowledge_cutoff", "recorded_at", "status", "result", "input_hash", "rearm_epoch")}


def evaluate(db, identifier, body, principal):
    row = get(db, identifier, lock=True)
    authority(db, principal, row.visibility)
    return evaluate_record(db, row, body.idempotency_key)


def evaluate_record(db, row, key):
    # All evaluations of a definition serialize against the same parent lock.
    row = get(db, row.id, lock=True)
    old = db.scalar(select(MonitorEvaluation).where(MonitorEvaluation.monitor_id == row.id, MonitorEvaluation.idempotency_key == key))
    if old:
        return evaluation_view(db, old)
    cutoff = now()
    state = lifecycle(db, row, cutoff)
    if state["state"] != "active":
        raise HTTPException(409, "Only the active current monitor definition can be evaluated")
    result = conditions.evaluate(db, conditions.CONDITION.validate_python(row.condition), row.fund_id, cutoff,
        row.max_source_age_days, shared=row.visibility == "workspace", resumed_after=state["resumed_after"])
    try:
        require_evaluation_sources(db, SimpleNamespace(visibility=row.visibility, result=result))
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        result = conditions.outcome('unknown', 'source_access_unavailable',
            'Supporting sources are no longer accessible. No condition result is inferred from unavailable evidence.')
    prior = db.scalar(select(MonitorEvaluation).where(MonitorEvaluation.monitor_id == row.id,
        MonitorEvaluation.recorded_at <= cutoff).order_by(MonitorEvaluation.recorded_at.desc()).limit(1))
    epoch = state["epoch"]
    if prior and (not state["resumed_after"] or prior.recorded_at >= state["resumed_after"]):
        epoch = prior.id if prior.result.get("rearm") else prior.rearm_epoch or epoch
    evaluation = MonitorEvaluation(id=new_id("mev"), monitor_id=row.id, knowledge_cutoff=cutoff,
        recorded_at=cutoff, status=result["status"], result=result, input_hash=sha256(result),
        rearm_epoch=epoch, idempotency_key=key, owner_id=row.owner_id, visibility=row.visibility)
    db.add(evaluation)
    db.flush()
    from services.investments.events import emit
    emit(db, "monitor.evaluated", evaluation)
    if result["status"] == "met":
        crossing_key = sha256([row.id, epoch])
        occurrence = db.scalar(select(MonitorOccurrence).where(MonitorOccurrence.monitor_id == row.id, MonitorOccurrence.crossing_key == crossing_key))
        if occurrence is None:
            occurrence = MonitorOccurrence(id=new_id("moc"), monitor_id=row.id, evaluation_id=evaluation.id,
                crossing_key=crossing_key, owner_id=row.owner_id, visibility=row.visibility, recorded_at=cutoff)
            db.add(occurrence)
            db.flush()
            workqueue.create_generated(db, row, evaluation, occurrence)
    elif result["status"] == "unknown" and row.due_at and row.due_at <= cutoff:
        workqueue.create_generated(db, row, evaluation)
    return evaluation_view(db, evaluation)


def occurrence_view(db, row, cutoff=None, *, include_history=True):
    query = select(MonitorOccurrenceReview).where(MonitorOccurrenceReview.occurrence_id == row.id,
        MonitorOccurrenceReview.recorded_at <= (cutoff or now()))
    events = list(db.scalars(query.order_by(MonitorOccurrenceReview.recorded_at, MonitorOccurrenceReview.id))) if include_history else []
    latest = events[-1] if events else db.scalar(query.order_by(MonitorOccurrenceReview.recorded_at.desc(), MonitorOccurrenceReview.id.desc()).limit(1))
    evaluation = db.get(MonitorEvaluation, row.evaluation_id)
    return {"id": row.id, "monitor_id": row.monitor_id, "recorded_at": row.recorded_at,
        "state": ("confirmed" if latest.action == "confirm" else "dismissed") if latest else "proposed",
        "review_revision": latest.id if latest else None,
        "evaluation": evaluation_view(db, evaluation), "history_included": include_history,
        "history": [history_event_view(event) for event in events]}


def occurrence_support(db, identifier, cutoff):
    """Read-only correction review; the original crossing and human review stay frozen."""
    if cutoff > now():
        raise HTTPException(422, 'Occurrence support cannot use a future knowledge cutoff')
    row = db.scalar(select(MonitorOccurrence).where(MonitorOccurrence.id == identifier,
        MonitorOccurrence.recorded_at <= cutoff))
    if row is None:
        raise HTTPException(404, 'Occurrence not found')
    monitor = get(db, row.monitor_id, cutoff)
    original = db.get(MonitorEvaluation, row.evaluation_id)
    require_evaluation_sources(db, original)
    result = conditions.evaluate(db, conditions.CONDITION.validate_python(monitor.condition), monitor.fund_id,
        cutoff, monitor.max_source_age_days, shared=monitor.visibility == 'workspace')
    # Historical evidence never bypasses its current access boundary.
    if any(conditions.source(db, eid, now(), 36500, shared=monitor.visibility == 'workspace') is None
            for eid in result['evidence_ids']):
        result = conditions.outcome('unknown', 'source_access_unavailable',
            'Supporting sources are no longer accessible. No condition result is inferred from unavailable evidence.')
    return {'occurrence_id': row.id, 'original_evaluation_id': original.id,
        'original_knowledge_cutoff': original.knowledge_cutoff, 'original_status': original.status,
        'knowledge_cutoff': cutoff, 'result': result,
        'status_changed': result['status'] != original.status,
        'inputs_changed': set(result['input_ids']) != set(original.result.get('input_ids', []))
            or set(result['evidence_ids']) != set(original.result.get('evidence_ids', [])),
        'qualification': 'Read-only review of the saved rule at this cutoff, independent of pause or rearm. '
            'Corrections, conflicts, freshness and source access can change support. The original occurrence and human review remain unchanged. '
            'This check creates no evaluation, alert or follow-up; use Evaluate to retain a new evaluation.'}


def review_occurrence(db, identifier, body, principal, *, include_history=True):
    row = db.scalar(select(MonitorOccurrence).where(MonitorOccurrence.id == identifier).with_for_update())
    if row is None:
        raise HTTPException(404, "Occurrence not found")
    authority(db, principal, row.visibility)
    old, digest = workqueue.actor_retry(db, MonitorOccurrenceReview, body, principal)
    if old:
        if old.occurrence_id != row.id:
            raise HTTPException(409, "Request key belongs to another occurrence")
        return occurrence_view(db, row, include_history=include_history)
    current = occurrence_view(db, row, include_history=False)
    if current["state"] != body.expected_state:
        raise HTTPException(409, "The occurrence review changed; reload before saving")
    target = "confirmed" if body.action == "confirm" else "dismissed"
    if current["state"] == target:
        raise HTTPException(409, "The occurrence already has this review state; its history is retained")
    db.add(MonitorOccurrenceReview(id=new_id("mor"), occurrence_id=row.id, action=body.action,
        rationale=body.rationale, actor_id=principal.user_id, visibility=row.visibility, owner_id=row.owner_id,
        recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest))
    db.flush()
    return occurrence_view(db, row, include_history=include_history)


def observe_event(db, body, principal):
    authority(db, principal, body.visibility)
    access.node(db, body.entity_id)
    access.evidence(db, body.evidence_id, shared=body.visibility == "workspace")
    if body.effective_at > now():
        raise HTTPException(422, "An event observation records the time of the cited status; future deadlines belong on the condition")
    old, digest = metrics.retry(db, EventObservation, body, principal)
    if old:
        return event_view(db, old)
    if body.supersedes_id:
        previous = db.get(EventObservation, body.supersedes_id)
        if previous is None or previous.owner_id != principal.user_id:
            raise HTTPException(404, "Your prior event observation was not found")
        if (previous.entity_id, previous.event_key, previous.visibility) != (body.entity_id, body.event_key, body.visibility):
            raise HTTPException(422, "An event correction must retain the entity, event key, and audience")
        # Serializing corrections prevents two successors from silently choosing a winner.
        db.scalar(select(EventObservation).where(EventObservation.id == previous.id).with_for_update())
        if db.scalar(select(EventObservation.id).where(EventObservation.supersedes_id == previous.id)):
            raise HTTPException(409, "Correct the latest event observation")
    row = EventObservation(id=new_id("eob"), **body.model_dump(exclude={"idempotency_key"}),
        recorded_at=now(), owner_id=principal.user_id, idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(row)
    db.flush()
    from services.investments.events import emit
    emit(db, "event_observation", row)
    return event_view(db, row)


def event_view(db, row):
    if row.visibility == 'private':
        from services.evidence.access import require_current_sources
        require_current_sources(db, access.evidence(db, row.evidence_id))
    return {key: getattr(row, key) for key in ("id", "entity_id", "event_key", "event_status", "effective_at",
        "recorded_at", "evidence_id", "supersedes_id", "owner_id", "visibility")}
