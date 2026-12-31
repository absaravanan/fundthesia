"""Compare frozen approved expectations with eligible observed data, then propose review."""
from datetime import timedelta
from decimal import Decimal, localcontext

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select

from db.investment_assumption_models import AssumptionObservationCheck
from db.investment_metric_models import MetricObservation
from db.investment_monitor_models import ResearchReviewItem
from db.investment_review_models import PublishedInvestmentReview
from db.types import new_id, now, sha256
from infra.workspace import current_scope
from services.auth.service import in_service_context
from services.investments import access, assumption_reviews, conditions, metrics, reviews, workqueue
from services.investments.assumption_contracts import AssumptionCheckRequest
from services.investments.monitor_contracts import ThesisCondition
from services.workflow.clock import parse_dt
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings


def calculate(db, assumption, cutoff, max_age_days, *, shared):
    condition, _ = conditions.expand_thesis(db, ThesisCondition(kind="thesis_condition", published_assumption_id=assumption.id, operator="lt"), assumption.fund_id, cutoff)
    conditions.validate(db, condition, assumption.fund_id)
    definition = metrics.definition(db, condition.metric.metric_id)
    observed = conditions.metric_value(db, condition.metric, cutoff, max_age_days, shared=shared)
    due = parse_dt(assumption.payload.get("review_due_at"))
    base = {"assumption_id": assumption.id, "assumption_title": assumption.payload["title"], "fund_id": assumption.fund_id,
        "expected": condition.threshold.model_dump(mode="json"), "metric": condition.metric.model_dump(mode="json"),
        "observation_ids": observed["input_ids"], "evidence_ids": observed["evidence_ids"],
        "sample_inputs": bool(assumption.payload.get("sample_inputs") or observed["sample_inputs"]),
        "review_overdue": bool(due and due <= cutoff), "max_source_age_days": max_age_days,
        "method": "observed_minus_frozen_expected/v1", "conviction_unchanged": True,
        "limitations": ["This comparison concerns a financial expectation, not the validity of the entire thesis.",
            "Reported values are analyst-entered from cited evidence. A review proposal requires human assessment.",
            "No observation check changes analyst conviction, invalidates a thesis, or authorizes a trade."]}
    bounds = (assumption.payload.get("expectation") or {}).get("expected_range")
    if bounds is not None:
        base.update(expected_range=bounds, range_position=None, method="observed_point_and_frozen_range/v2")
    if observed["status"] == "unknown":
        return {**base, "status": "unknown", "proposed_effect": "unresolved", "reason": observed["reason"],
            "explanation": observed["explanation"], "actual": None, "absolute_delta": None, "relative_delta": None,
            "is_prior_expectation": None, "favorable": None}
    actual, expected = observed["value"], condition.threshold.value
    with localcontext() as context:
        context.prec = 60
        delta = actual - expected
        relative = (delta / abs(expected)).quantize(Decimal("0.000000000001")) if expected else None
    observations = [db.get(MetricObservation, identifier) for identifier in observed["input_ids"]]
    eligible = [row for row in observations if row and conditions.source(db, row.evidence_id, cutoff, max_age_days, shared=shared)]
    expected_recorded = parse_dt((assumption.payload.get("expectation") or {}).get("recorded_at"))
    prior = bool(expected_recorded and eligible and expected_recorded < min(row.available_at for row in eligible))
    favorable = None if definition.favorable_direction == "uninterpreted" or delta == 0 else (delta > 0 if definition.favorable_direction == "higher" else delta < 0)
    position = metrics.range_position(actual, bounds)
    if position == "within":
        favorable = None
    effect = "neutral" if delta == 0 or position == "within" else "unresolved" if favorable is None or not prior else "supporting" if favorable else "challenging"
    interpretation = "in line with" if delta == 0 else "above" if delta > 0 else "below"
    if bounds is not None:
        base["range_position"] = position
    return {**base, "status": "compatible", "proposed_effect": effect, "reason": "frozen_expectation_comparison",
        "actual": str(actual), "absolute_delta": str(delta), "relative_delta": str(relative) if relative is not None else None,
        "is_prior_expectation": prior, "favorable": favorable, "favorable_direction": definition.favorable_direction,
        "explanation": f"The eligible reported value is {interpretation} the frozen expectation. " + (
            "The original expectation predates source availability." if prior else "This is a retrospective comparison; it is not a prior forecast check.") + (
            f" The observed value is {position} the inclusive expected range [{bounds['lower']}, {bounds['upper']}]. Deltas use the explicit point expectation." if bounds else "")}


def proposal_item(db, assumption, result, input_hash, *, visibility, owner_id, cutoff):
    if not (result["proposed_effect"] == "challenging" or (result["status"] == "unknown" and result["review_overdue"])):
        return None
    identity = [assumption.id, input_hash, "workspace" if visibility == "workspace" else owner_id]
    key = "assumption-observation:" + sha256(identity)
    existing = db.scalar(select(ResearchReviewItem).where(ResearchReviewItem.generation_key == key))
    if existing:
        return existing
    shared = visibility == "workspace"
    if not shared and current_scope().user_id != owner_id:
        raise PermissionError("Personal observation review belongs to the executing member")
    item = ResearchReviewItem(id=new_id("rri"), fund_id=assumption.fund_id,
        title=("Review financial expectation: " if result["status"] == "compatible" else "Review expectation coverage: ") + assumption.payload["title"],
        description="Automated review proposal. " + result["explanation"] + " This concerns the frozen financial expectation; a person must assess its thesis implication. Conviction has not changed.",
        assignee_id=assumption.authored_by if shared else owner_id, due_at=cutoff + timedelta(days=2),
        priority="high" if result["proposed_effect"] == "challenging" and assumption.payload.get("importance") == "critical" else "medium",
        source_kind="assumption_observation", finding_id=None, published_review_id=assumption.id, occurrence_id=None, monitor_id=None,
        evidence_ids=result["evidence_ids"], generation_key=key, recorded_at=cutoff,
        idempotency_key=key, request_hash=sha256(identity), visibility=visibility, owner_id=owner_id)
    reviews.marked_add(db, item, "investment_review_items")
    workqueue.notify_assignment(db, item)
    return item


def perform(db, body, owner_id, *, trusted=False, include_review_history=True):
    if trusted and (not in_service_context() or body.visibility != "workspace"):
        raise PermissionError("Automated assumption checks require shared workspace service scope")
    cutoff = now()
    assumption = db.scalar(select(PublishedInvestmentReview).where(PublishedInvestmentReview.id == body.published_assumption_id).with_for_update())
    if assumption is None or assumption.kind != "assumption" or assumption.fund_id != body.fund_id:
        raise HTTPException(422, "Select an approved assumption for this fund")
    digest = sha256(body.model_dump(mode="json"))
    previous = db.scalar(select(AssumptionObservationCheck).where(AssumptionObservationCheck.owner_id == owner_id,
        AssumptionObservationCheck.idempotency_key == body.idempotency_key))
    if previous:
        if previous.request_hash != digest:
            raise HTTPException(409, "Request key was already used for a different observation check")
        return view(db, previous, include_review_history=include_review_history)
    latest = db.scalar(select(PublishedInvestmentReview.id).where(PublishedInvestmentReview.record_id == assumption.record_id,
        PublishedInvestmentReview.kind == "assumption", PublishedInvestmentReview.published_at <= cutoff)
        .order_by(PublishedInvestmentReview.published_at.desc(), PublishedInvestmentReview.id.desc()).limit(1))
    if latest != assumption.id:
        raise HTTPException(409, "The assumption has a newer approved revision; check its current expectation")
    result = calculate(db, assumption, cutoff, body.max_source_age_days, shared=body.visibility == "workspace")
    input_hash = sha256([assumption.id, result])
    item = proposal_item(db, assumption, result, input_hash, visibility=body.visibility, owner_id=owner_id, cutoff=cutoff)
    row = AssumptionObservationCheck(id=new_id("aoc"), fund_id=assumption.fund_id, published_assumption_id=assumption.id,
        review_item_id=item.id if item else None, result=result, input_hash=input_hash,
        knowledge_cutoff=cutoff, recorded_at=cutoff, idempotency_key=body.idempotency_key,
        request_hash=digest, visibility=body.visibility, owner_id=owner_id)
    reviews.marked_add(db, row, "assumption_observation_checks")
    return view(db, row, include_review_history=include_review_history)


def check(db, body, principal, *, include_review_history=True):
    access.writer(db, principal, role="operator" if body.visibility == "workspace" else "analyst")
    access.writer(db, principal, capability_path="/intel/theses")
    access.node(db, body.fund_id, "fund")
    return perform(db, body, principal.user_id, include_review_history=include_review_history)


def require_sources(db, row):
    from services.evidence.access import require_current_sources
    if row.visibility != "private":
        return
    identifiers = set(row.result.get("observation_ids") or [])
    if len(identifiers) > 2000:
        raise HTTPException(404, "Private observation check source access cannot be established")
    observations = list(db.scalars(select(MetricObservation).where(MetricObservation.id.in_(identifiers)))) if identifiers else []
    if {item.id for item in observations} != identifiers:
        raise HTTPException(404, "Private observation check inputs are unavailable")
    evidence_ids = set(row.result.get("evidence_ids") or []) | {item.evidence_id for item in observations}
    if len(evidence_ids) > 2000:
        raise HTTPException(404, "Private observation check source access cannot be established")
    for identifier in sorted(evidence_ids):
        require_current_sources(db, access.evidence(db, identifier))


def view(db, row, cutoff=None, *, include_review_history=True, include_review_item=True):
    require_sources(db, row)
    cutoff = cutoff or now()
    item = db.get(ResearchReviewItem, row.review_item_id) if include_review_item and row.review_item_id else None
    assumption = db.get(PublishedInvestmentReview, row.published_assumption_id)
    current = db.scalar(select(PublishedInvestmentReview.id).where(PublishedInvestmentReview.record_id == assumption.record_id,
        PublishedInvestmentReview.kind == "assumption", PublishedInvestmentReview.published_at <= cutoff)
        .order_by(PublishedInvestmentReview.published_at.desc(), PublishedInvestmentReview.id.desc()).limit(1)) if assumption else None
    selector = row.result["metric"]
    newer = select(MetricObservation.id).where(MetricObservation.recorded_at > row.knowledge_cutoff,
        MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff,
        or_(MetricObservation.supersedes_id.in_(row.result["observation_ids"]), and_(
            MetricObservation.entity_id == selector["entity_id"], MetricObservation.metric_id == selector["metric_id"],
            MetricObservation.period == selector["period"], MetricObservation.accounting_basis == selector["accounting_basis"],
            MetricObservation.consolidation_scope == selector["consolidation_scope"], MetricObservation.currency == selector["currency"],
            MetricObservation.source_kind == selector["source_kind"])))
    if row.visibility == "workspace":
        newer = newer.where(MetricObservation.visibility == "workspace")
    return {key: getattr(row, key) for key in ("id", "fund_id", "published_assumption_id", "knowledge_cutoff", "recorded_at", "input_hash", "result", "visibility", "owner_id")} | {
        "thesis_id": assumption.payload.get("thesis_id") if assumption else None, "assumption_current": current == row.published_assumption_id,
        "newer_inputs_recorded": db.scalar(newer.limit(1)) is not None,
        "review_item": workqueue.project(db, item, cutoff, include_history=include_review_history) if item and item.recorded_at <= cutoff else None}


def scheduled(db):
    """Bounded shared-only sweep, under the explicitly enabled investment job."""
    if not in_service_context():
        raise PermissionError("Scheduled assumption review requires trusted workspace automation")
    settings = resolved_settings(db)
    try:
        require_path(settings, "/intel/theses")
    except HTTPException as exc:
        if exc.status_code == 404:
            return
        raise
    at = now()
    publications = [row for row in assumption_reviews.latest_publications(db, at) if row.payload.get("expectation")]
    checked = dict(db.execute(select(AssumptionObservationCheck.published_assumption_id, func.max(AssumptionObservationCheck.recorded_at)).where(
        AssumptionObservationCheck.visibility == "workspace").group_by(AssumptionObservationCheck.published_assumption_id)).all())
    last_input = db.scalar(select(func.max(MetricObservation.recorded_at)).where(MetricObservation.visibility == "workspace", MetricObservation.recorded_at <= at))
    publications.sort(key=lambda row: (row.id in checked, checked.get(row.id, row.published_at), row.id))
    for row in publications[:100]:
        if row.id in checked and checked[row.id] + timedelta(minutes=60) > at and (not last_input or last_input <= checked[row.id]):
            continue
        key = "scheduled-assumption:" + sha256([row.id, int(at.timestamp()) // 120])
        body = AssumptionCheckRequest(fund_id=row.fund_id, published_assumption_id=row.id, visibility="workspace", idempotency_key=key)
        perform(db, body, current_scope().user_id, trusted=True)
