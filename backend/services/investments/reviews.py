"""Private revisions → previewed selection → assigned review → optional shared record.

All state transitions append events; reviewers never read the original private
draft or its unselected dependencies. Callers own the transaction.
"""
from decimal import Decimal
from urllib.parse import urlencode

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select

from db.auth_models import User
from db.investment_metric_models import ExpectationRevision
from db.investment_models import PortfolioSnapshot
from db.investment_review_models import (
    InvestmentDecision,
    InvestmentReviewerGrant,
    InvestmentReviewEvent,
    InvestmentSubmission,
    PublishedInvestmentReview,
    ThesisAssumption,
)
from db.session_models import WorkspaceMember
from db.types import new_id, now, sha256
from db.workspace_models import Workspace
from infra.workspace import current_scope
from services.investments import access, metrics
from services.portfolio import imports as portfolio
from services.publication import PublicationError, snapshots, source_check

MODELS = {"assumption": ThesisAssumption, "decision": InvestmentDecision}


def json_value(value):
    return jsonable_encoder(value, custom_encoder={Decimal: str})


def marked_add(db, row, key):
    db.info.setdefault(key, set()).add(row.id)
    db.add(row)
    db.flush()
    return row


def active_member(db, user_id):
    scope = current_scope()
    row = db.execute(select(WorkspaceMember, User).join(User, WorkspaceMember.user_id == User.user_id).where(
        WorkspaceMember.workspace_id == scope.workspace_id, WorkspaceMember.user_id == user_id)).first()
    if row is None or row[0].read_only or row[1].read_only or row[0].role not in ("analyst", "operator", "admin"):
        return None
    return row


def latest_grant(db, user_id, cutoff=None):
    return db.scalar(select(InvestmentReviewerGrant).where(InvestmentReviewerGrant.user_id == user_id,
        InvestmentReviewerGrant.recorded_at <= (cutoff or now())).order_by(InvestmentReviewerGrant.version.desc()).limit(1))


def reviewer_enabled(db, user_id):
    member = active_member(db, user_id)
    grant = latest_grant(db, user_id)
    return bool(member and grant and grant.enabled and grant.membership_id == member[0].id)


def reviewers(db, principal):
    rows = db.execute(select(WorkspaceMember, User).join(User, WorkspaceMember.user_id == User.user_id)
        .where(WorkspaceMember.workspace_id == current_scope().workspace_id).order_by(User.name, User.user_id))
    result = []
    for member, user in rows:
        grant = latest_grant(db, user.user_id)
        eligible = not (member.read_only or user.read_only) and member.role in ("analyst", "operator", "admin")
        enabled = bool(eligible and grant and grant.enabled and grant.membership_id == member.id)
        if enabled or principal.role == "admin":
            result.append({"user_id": user.user_id, "name": user.name or user.user_id,
                "eligible": eligible, "enabled": enabled, "version": grant.version if grant else 0,
                "self": user.user_id == principal.user_id})
    return {"reviewers": result, "can_manage": principal.role == "admin" and not principal.read_only and principal.agent is None,
            "independent_review": True}


def grant_reviewer(db, body, principal):
    access.writer(db, principal, role="admin")
    if principal.agent:
        raise HTTPException(403, "A human administrator must grant investment review access")
    db.scalar(select(Workspace).where(Workspace.id == current_scope().workspace_id).with_for_update())
    access.writer(db, principal, role="admin")
    member = active_member(db, body.user_id)
    if body.enabled and member is None:
        raise HTTPException(422, "An investment reviewer must be a current writable Analyst, Operator, or Admin")
    previous = latest_grant(db, body.user_id)
    version = previous.version if previous else 0
    if body.expected_version != version:
        raise HTTPException(409, "Reviewer access changed; reload before saving")
    if member is None and previous is None:
        raise HTTPException(404, "Workspace member not found")
    row = InvestmentReviewerGrant(id=new_id("irg"), user_id=body.user_id,
        membership_id=member[0].id if member else previous.membership_id,
        version=version + 1, enabled=body.enabled, granted_by=principal.user_id, recorded_at=now())
    marked_add(db, row, "investment_reviewer_grants")
    from services import audit
    audit.record(db, actor=principal.actor, action="investment.reviewer_grant", target=body.user_id,
        detail={"enabled": body.enabled, "version": row.version})
    return reviewers(db, principal)


def predecessor(db, model, body, principal):
    if not body.previous_id:
        return None
    row = db.scalar(select(model).where(model.id == body.previous_id).with_for_update())
    if row is None or row.owner_id != principal.user_id:
        raise HTTPException(404, "Private revision not found")
    if row.fund_id != body.fund_id:
        raise HTTPException(422, "A revision cannot change its fund")
    if db.scalar(select(model.id).where(model.previous_id == row.id)):
        raise HTTPException(409, "This revision has already been replaced; open the latest version")
    return row


def validate_evidence(db, identifiers):
    if len(set(identifiers)) != len(identifiers):
        raise HTTPException(422, "Select distinct evidence references")
    for identifier in identifiers:
        access.evidence(db, identifier)


def save_assumption(db, body, principal):
    access.writer(db, principal, capability_path="/intel/theses")
    access.node(db, body.fund_id, "fund")
    access.node(db, body.thesis_id, "thesis")
    validate_evidence(db, body.evidence_ids)
    old, digest = metrics.retry(db, ThesisAssumption, body, principal)
    if old:
        return revision_view(db, old)
    previous = predecessor(db, ThesisAssumption, body, principal)
    if previous and previous.thesis_id != body.thesis_id:
        raise HTTPException(422, "An assumption revision cannot change its thesis")
    if body.expectation_id:
        expectation = db.get(ExpectationRevision, body.expectation_id)
        if expectation is None or expectation.owner_id != principal.user_id:
            raise HTTPException(404, "Your private expectation was not found")
        if expectation.fund_id != body.fund_id or expectation.thesis_id not in (None, body.thesis_id):
            raise HTTPException(422, "The selected expectation belongs to a different fund or thesis")
    values = body.model_dump(exclude={"idempotency_key"})
    if body.event_expectation:
        access.node(db, body.event_expectation.entity_id)
        values['event_expectation'] = body.event_expectation.model_dump(mode='json')
    row = ThesisAssumption(id=new_id("asm"), record_id=previous.record_id if previous else new_id("assumption"),
        **values, visibility="private", owner_id=principal.user_id,
        idempotency_key=body.idempotency_key, request_hash=digest, recorded_at=now())
    db.add(row)
    db.flush()
    if previous:
        withdraw_superseded(db, previous, "assumption", principal)
    from services.investments.events import emit
    emit(db, "thesis.revised", row)
    return revision_view(db, row)


def save_decision(db, body, principal):
    access.writer(db, principal)
    access.node(db, body.fund_id, "fund")
    if body.instrument_id:
        access.node(db, body.instrument_id, "instrument")
    if body.thesis_id:
        access.node(db, body.thesis_id, "thesis")
    validate_evidence(db, body.evidence_ids)
    old, digest = metrics.retry(db, InvestmentDecision, body, principal)
    if old:
        return revision_view(db, old)
    snapshot = db.get(PortfolioSnapshot, body.snapshot_id)
    if snapshot is None or snapshot.fund_id != body.fund_id or snapshot.recorded_at > now() or snapshot.effective_at > now():
        raise HTTPException(422, "Select an accepted snapshot belonging to this fund")
    if body.proposed_weight is not None:
        if not body.instrument_id:
            raise HTTPException(422, "A proposed weight requires a selected instrument")
        if snapshot.exposure_basis == "long_only" and body.proposed_weight < 0:
            raise HTTPException(422, "A long-only decision cannot propose a negative position")
        current = current_weight(db, snapshot, body.instrument_id)
        if current is None:
            raise HTTPException(422, "This partial snapshot does not disclose the instrument; current weight is unknown")
        if body.action == "exit" and body.proposed_weight != 0:
            raise HTTPException(422, "An exit decision must propose zero weight")
        if body.action in ("hold", "no_action") and body.proposed_weight != current:
            raise HTTPException(422, "Hold and no-action decisions must retain the disclosed current weight")
    previous = predecessor(db, InvestmentDecision, body, principal)
    if previous and (previous.instrument_id, previous.thesis_id) != (body.instrument_id, body.thesis_id):
        raise HTTPException(422, "Decision revisions must retain their instrument and thesis")
    row = InvestmentDecision(id=new_id("idr"), record_id=previous.record_id if previous else new_id("decision"),
        **body.model_dump(exclude={"idempotency_key"}), visibility="private", owner_id=principal.user_id,
        authored_by_agent=principal.agent,
        idempotency_key=body.idempotency_key, request_hash=digest, recorded_at=now())
    db.add(row)
    db.flush()
    if previous:
        withdraw_superseded(db, previous, "decision", principal)
    from services.investments.events import emit
    emit(db, "decision.recorded", row)
    return revision_view(db, row)


def current_weight(db, snapshot, instrument_id):
    position = next((p for p in portfolio.snapshot_positions(db, snapshot) if p.instrument_id == instrument_id), None)
    return position.weight if position else Decimal(0) if snapshot.scope == "complete_snapshot" else None


def require_revision_sources(db, row):
    """Private originals retain current access to every cited source.

    Consented participant selections and approved publications are distinct
    records; reading them never grants access to this private original.
    """
    from services.evidence.access import require_current_sources
    for identifier in row.evidence_ids or []:
        evidence = access.evidence(db, identifier)
        if evidence.visibility != 'private':
            require_current_sources(db, evidence)
    if isinstance(row, ThesisAssumption) and row.expectation_id:
        expectation = db.get(ExpectationRevision, row.expectation_id)
        if expectation is None:
            raise HTTPException(404, 'Private assumption expectation is unavailable')
        return metrics.expectation_view(expectation, db)
    return None


def revision_view(db, row):
    expectation = require_revision_sources(db, row)
    keys = ("id", "record_id", "previous_id", "fund_id", "title", "rationale", "review_due_at", "evidence_ids", "recorded_at", "owner_id")
    result = {key: getattr(row, key) for key in keys}
    from db.kg_models import Node
    fund = db.get(Node, row.fund_id)
    result["fund_name"] = fund.name if fund else row.fund_id
    result["visibility"] = "private"
    result["kind"] = "assumption" if isinstance(row, ThesisAssumption) else "decision"
    if isinstance(row, ThesisAssumption):
        result.update({key: getattr(row, key) for key in ("thesis_id", "statement", "importance", "invalidation", "expectation_id", "conviction", "event_expectation")})
        result["expectation"] = expectation
    else:
        result.update({key: getattr(row, key) for key in ("snapshot_id", "instrument_id", "thesis_id", "action", "proposed_weight", "alternatives", "risks", "expected_outcome", "authored_by_agent")})
        snapshot = db.get(PortfolioSnapshot, row.snapshot_id)
        result["current_weight"] = current_weight(db, snapshot, row.instrument_id) if row.instrument_id else None
        result["sample_inputs"] = snapshot.sample
    return json_value(result)


def selection_payload(db, row):
    value = revision_view(db, row)
    for key in ("id", "previous_id", "visibility", "evidence_ids", "expectation_id"):
        value.pop(key, None)
    expected_range = value.get("expectation", {}).get("expected_range") if value.get("expectation") else None
    if value.get("expectation"):
        value["expectation"] = {key: value["expectation"][key] for key in (
            "entity_id", "metric_id", "value", "period", "accounting_basis", "consolidation_scope", "recorded_at")}
    if expected_range is not None:
        value["expectation"]["expected_range"] = expected_range
    if isinstance(row, InvestmentDecision):
        snapshot = db.get(PortfolioSnapshot, row.snapshot_id)
        view = portfolio.snapshot_view(db, snapshot)
        value["portfolio_context"] = {"snapshot_id": snapshot.id, "effective_at": snapshot.effective_at,
            "recorded_at": snapshot.recorded_at, "coverage": view.coverage.model_dump(mode="json"),
            "base_currency": snapshot.base_currency}
    return json_value(value)


def selection(db, body, principal):
    access.writer(db, principal)
    row = db.get(MODELS[body.kind], body.revision_id)
    if row is None or row.owner_id != principal.user_id:
        raise HTTPException(404, "Your private revision was not found")
    if principal.user_id == body.reviewer_id:
        raise HTTPException(422, "Choose an independent reviewer; you cannot review your own research")
    if not reviewer_enabled(db, body.reviewer_id):
        raise HTTPException(422, "The selected person does not have active investment reviewer access")
    if db.scalar(select(MODELS[body.kind].id).where(MODELS[body.kind].previous_id == row.id)):
        raise HTTPException(409, "This draft has a newer revision; review the latest version")
    payload = selection_payload(db, row)
    try:
        quoted = snapshots(db, row.evidence_ids) if row.evidence_ids else []
    except PublicationError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    payload["sample_inputs"] = bool(payload.get("sample_inputs") or any(
        metrics.sample_evidence(db, access.evidence(db, identifier)) for identifier in row.evidence_ids))
    identity = {"payload": payload, "evidence": quoted, "reviewer": body.reviewer_id, "target": body.target,
                "grant_version": latest_grant(db, body.reviewer_id).version}
    return row, payload, quoted, sha256(identity)


def preview(db, body, principal):
    row, payload, quoted, digest = selection(db, body, principal)
    return {"revision_id": row.id, "kind": body.kind, "reviewer_id": body.reviewer_id, "target": body.target,
            "payload": payload, "evidence": public_evidence(quoted), "preview_hash": digest,
            "sharing": "Only this selected content and evidence will be shared with the named reviewer. "
                       + ("Approval will also publish this selection to the workspace." if body.target == "workspace" else "Approval will keep this record between you and the named reviewer.")}


def submit(db, body, principal):
    access.writer(db, principal)
    db.scalar(select(Workspace).where(Workspace.id == current_scope().workspace_id).with_for_update())
    access.writer(db, principal)
    existing, digest = metrics.retry(db, InvestmentSubmission, body, principal)
    if existing:
        return submission_view(db, existing, principal)
    # Serialize against owner edits so an approved/submitted selection cannot
    # race with a replacement of the original revision.
    source = db.scalar(select(MODELS[body.kind]).where(MODELS[body.kind].id == body.revision_id).with_for_update())
    if source is None:
        raise HTTPException(404, "Private revision not found")
    row, payload, quoted, preview_hash = selection(db, body, principal)
    if body.expected_preview_hash != preview_hash:
        raise HTTPException(409, "Selected content, evidence, or reviewer access changed; preview again")
    duplicate = db.scalar(select(InvestmentSubmission.id).where(InvestmentSubmission.owner_id == principal.user_id,
        InvestmentSubmission.preview_hash == preview_hash))
    if duplicate:
        raise HTTPException(409, "This selected revision already has a review submission; open its existing review")
    submission = InvestmentSubmission(id=new_id("irs"), owner_id=principal.user_id, recipient_id=body.reviewer_id,
        visibility="private", fund_id=row.fund_id, assumption_id=row.id if body.kind == "assumption" else None,
        decision_id=row.id if body.kind == "decision" else None, target=body.target,
        payload=payload, evidence_snapshot=quoted, preview_hash=preview_hash, recorded_at=now(),
        idempotency_key=body.idempotency_key, request_hash=digest)
    marked_add(db, submission, "investment_submissions")
    notify_review(db, submission, submission.recipient_id, "Investment review assigned", "submitted")
    return submission_view(db, submission, principal)


def notify_review(db, submission, recipient, title, identity):
    """Only the consented participant selection enters the Inbox link."""
    from infra.notifications import notify
    if active_member(db, recipient) is None:
        return
    path = "/intel/book" if submission.decision_id else "/intel/drafts"
    query = {"submission_id": submission.id}
    if submission.decision_id:
        query.update(fund=submission.fund_id, view="decisions")
    notify(title, submission.payload["title"], user_id=recipient, source_kind="investment_review",
        source_ref=submission.id, dedupe_key=f"investment-submission:{submission.id}:{identity}",
        data={"links": [{"label": "Open selected review", "url": path + "?" + urlencode(query)}]}, db=db)


def public_evidence(evidence):
    return [{key: quote.get(key) for key in ("value", "unit", "source_title", "source_url", "available_at")} for quote in evidence]


def events(db, submission_id, cutoff=None):
    return list(db.scalars(select(InvestmentReviewEvent).where(InvestmentReviewEvent.submission_id == submission_id,
        InvestmentReviewEvent.recorded_at <= (cutoff or now())).order_by(InvestmentReviewEvent.recorded_at, InvestmentReviewEvent.id)))


def state(db, submission, cutoff=None):
    return submission_states(db, [submission], cutoff or now()).get(submission.id, 'submitted')


def submission_states(db, rows, cutoff):
    """The last transition determines state; outcome reviews cannot change it."""
    if not rows:
        return {}
    query = select(InvestmentReviewEvent.submission_id, InvestmentReviewEvent.action).where(
        InvestmentReviewEvent.submission_id.in_([row.id for row in rows]), InvestmentReviewEvent.recorded_at <= cutoff,
        InvestmentReviewEvent.action.in_(['approve', 'return', 'withdraw'])).distinct(InvestmentReviewEvent.submission_id).order_by(
        InvestmentReviewEvent.submission_id, InvestmentReviewEvent.recorded_at.desc(), InvestmentReviewEvent.id.desc())
    names = {'approve': 'approved', 'return': 'returned', 'withdraw': 'withdrawn'}
    return {identifier: names[action] for identifier, action in db.execute(query)}


def event_view(event):
    return {"id": event.id, "action": event.action, "rationale": event.rationale,
        "outcome": event.outcome, "actor_id": event.owner_id, "recorded_at": event.recorded_at}


def submission_view(db, submission, principal, cutoff=None, *, include_history=True, projected_state=None, reviewer_eligible=None):
    history = events(db, submission.id, cutoff) if include_history else []
    if projected_state is not None:
        status = projected_state
    elif include_history:
        status = 'submitted'
        for event in history:
            status = {'approve': 'approved', 'return': 'returned', 'withdraw': 'withdrawn'}.get(event.action, status)
    else:
        status = state(db, submission, cutoff)
    eligible = reviewer_enabled(db, principal.user_id) if reviewer_eligible is None and status == 'submitted' and principal.user_id == submission.recipient_id else reviewer_eligible
    return {"id": submission.id, "kind": "assumption" if submission.assumption_id else "decision",
        "revision_id": submission.assumption_id or submission.decision_id,
        "fund_id": submission.fund_id, "owner_id": submission.owner_id, "reviewer_id": submission.recipient_id,
        "target": submission.target, "state": status, "payload": submission.payload,
        "evidence": public_evidence(submission.evidence_snapshot), "recorded_at": submission.recorded_at,
        "can_review": status == "submitted" and principal.user_id == submission.recipient_id and not principal.read_only
                      and principal.agent is None and bool(eligible),
        "events": [event_view(event) for event in history],
        **({"history_included": False, "knowledge_cutoff": cutoff or now()} if not include_history else {})}


def compact_submissions(db, rows, principal, cutoff):
    states = submission_states(db, rows, cutoff)
    needs_reviewer = any(row.recipient_id == principal.user_id and states.get(row.id, 'submitted') == 'submitted' for row in rows)
    eligible = reviewer_enabled(db, principal.user_id) if needs_reviewer else False
    return [submission_view(db, row, principal, cutoff, include_history=False,
        projected_state=states.get(row.id, 'submitted'), reviewer_eligible=eligible) for row in rows]


def review(db, submission_id, body, principal):
    access.writer(db, principal)
    db.scalar(select(Workspace).where(Workspace.id == current_scope().workspace_id).with_for_update())
    access.writer(db, principal)
    if principal.agent:
        raise HTTPException(403, "Investment approvals and outcome reviews require a human")
    submission = db.scalar(select(InvestmentSubmission).where(InvestmentSubmission.id == submission_id).with_for_update())
    if submission is None:
        raise HTTPException(404, "Review submission not found")
    existing, digest = metrics.retry(db, InvestmentReviewEvent, body, principal)
    if existing:
        if existing.submission_id != submission.id:
            raise HTTPException(409, "Idempotency key belongs to another review")
        return submission_view(db, submission, principal)
    status = state(db, submission)
    if status != body.expected_state:
        raise HTTPException(409, "Review state changed; reload before acting")
    if body.action in ("approve", "return"):
        if principal.user_id != submission.recipient_id or not reviewer_enabled(db, principal.user_id):
            raise HTTPException(403, "Only the explicitly granted, assigned reviewer may approve or return this selection")
        if status != "submitted":
            raise HTTPException(409, "Only a pending submission can be approved or returned")
    elif body.action == "withdraw":
        if principal.user_id != submission.owner_id or status != "submitted":
            raise HTTPException(403, "Only the author may withdraw a pending submission")
    elif status != "approved" or body.outcome is None:
        raise HTTPException(422, "An outcome review requires an approved decision and structured assessments")
    elif principal.user_id != submission.owner_id and not reviewer_enabled(db, principal.user_id):
        raise HTTPException(403, "Reviewer access is no longer active; only the author may append an outcome review")
    if body.action != "outcome_review" and body.outcome is not None:
        raise HTTPException(422, "Outcome assessments belong in an outcome review")
    if body.action == "approve":
        try:
            source_check(db, submission.evidence_snapshot)
        except PublicationError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
    other = submission.owner_id if principal.user_id == submission.recipient_id else submission.recipient_id
    event = InvestmentReviewEvent(id=new_id("ire"), owner_id=principal.user_id, recipient_id=other,
        visibility="private", submission_id=submission.id, action=body.action, rationale=body.rationale,
        outcome=body.outcome.model_dump(mode="json") if body.outcome else None,
        recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    marked_add(db, event, "investment_review_events")
    if body.action == "approve" and submission.target == "workspace":
        publication = PublishedInvestmentReview(id=new_id("ipr"), submission_id=submission.id,
            fund_id=submission.fund_id, record_id=submission.payload["record_id"],
            kind="assumption" if submission.assumption_id else "decision", payload=submission.payload,
            evidence_snapshot=public_evidence(submission.evidence_snapshot), authored_by=submission.owner_id,
            approved_by=principal.user_id, published_at=now())
        marked_add(db, publication, "investment_publications")
        from services.investments.events import emit
        emit(db, "thesis.published" if publication.kind == "assumption" else "decision.published",
            publication, owner_id=publication.authored_by, visibility="workspace")
    notify_review(db, submission, other, "Investment review " + body.action.replace("_", " "), event.id)
    return submission_view(db, submission, principal)


def withdraw_superseded(db, previous, kind, principal):
    column = InvestmentSubmission.assumption_id if kind == "assumption" else InvestmentSubmission.decision_id
    pending = list(db.scalars(select(InvestmentSubmission).where(column == previous.id).with_for_update()))
    for submission in pending:
        if state(db, submission) != "submitted":
            continue
        event = InvestmentReviewEvent(id=new_id("ire"), owner_id=principal.user_id,
            recipient_id=submission.recipient_id, visibility="private", submission_id=submission.id,
            action="withdraw", rationale="The author created a newer revision; this pending selection was superseded.",
            outcome=None, recorded_at=now(), idempotency_key=f"superseded:{submission.id}", request_hash=sha256([previous.id, submission.id]))
        marked_add(db, event, "investment_review_events")
        notify_review(db, submission, submission.recipient_id, "Investment review superseded", event.id)
