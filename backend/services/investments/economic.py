"""Checked, attributable revisions; economic relevance never rewrites a finding."""
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import select

from db.insight_models import Insight, Story
from db.investment_metric_models import ExpectationComparison, ExpectationRevision
from db.investment_relevance_models import EconomicRelationship, FundFindingAssessment, FundRelevancePolicy
from db.investment_review_models import PublishedInvestmentReview
from db.kg_models import Node
from db.types import new_id, now, sha256
from db.workflow_privacy import workflow_is_private
from services.investments import access, conditions, metrics
from services.workflow.clock import parse_dt


def finding(db, identifier, cutoff, *, shared=False, include_retracted=False):
    row = db.get(Insight, identifier)
    if row is None:
        raise HTTPException(404, "Eligible finding not found")
    # Scoring history stores database observation time separately from a
    # source's claimed availability. Never redate today's edited finding.
    history = [entry for entry in row.history or [] if parse_dt(entry.get("at")) and parse_dt(entry["at"]) <= cutoff]
    if not history:
        raise HTTPException(404, "The finding has no retained representation at this knowledge cutoff")
    data = dict(history[-1]["state"])
    for key in ("created_at", "available_at", "published_at"):
        data[key] = parse_dt(data.get(key))
    item = SimpleNamespace(**data)
    allowed = ("published", "verified", "caveated", "retracted") if include_retracted else ("published", "verified", "caveated")
    if item.created_at > cutoff or item.available_at is None or item.available_at > cutoff or item.status not in allowed:
        raise HTTPException(404, "Eligible finding not found at this cutoff")
    story = db.get(Story, item.story_id)
    if story is None:
        raise HTTPException(404, "Finding source context is unavailable")
    if shared and (workflow_is_private(db, item.run_id) or workflow_is_private(db, story.run_id)):
        raise HTTPException(422, "Publish the selected private finding before creating shared fund research")
    return item


def cited(db, identifiers, *, shared=False, cutoff=None):
    cutoff = cutoff or now()
    sources = [conditions.source(db, identifier, cutoff, 36500, shared=shared) for identifier in identifiers]
    if not identifiers or any(source is None for source in sources):
        raise HTTPException(422, "Each selected item needs accessible cited source evidence at this cutoff")
    return any(source["sample_inputs"] for source in sources)


def predecessor(db, model, identifier, principal, retained):
    if identifier is None:
        return None
    row = db.scalar(select(model).where(model.id == identifier).with_for_update())
    if row is None:
        raise HTTPException(404, "Prior revision not found")
    if row.visibility == "private" and row.owner_id != principal.user_id:
        raise HTTPException(403, "Only the author can revise private research")
    if any(getattr(row, key) != value for key, value in retained.items()):
        raise HTTPException(422, "A revision must retain its subjects and audience")
    if db.scalar(select(model.id).where(model.previous_id == row.id)):
        raise HTTPException(409, "Revise the latest record")
    return row


def relationship_view(db, row, cutoff=None):
    require_relationship_sources(db, row)
    subject, instrument = db.get(Node, row.subject_id), db.get(Node, row.instrument_id)
    return {key: getattr(row, key) for key in ("id", "record_id", "previous_id", "subject_id", "instrument_id", "definition",
        "evidence_ids", "valid_from", "valid_to", "recorded_at", "visibility", "owner_id")} | {
        "subject_name": subject.name if subject else row.subject_id, "instrument_name": instrument.name if instrument else row.instrument_id,
        "superseded": db.scalar(select(EconomicRelationship.id).where(EconomicRelationship.previous_id == row.id,
            EconomicRelationship.recorded_at <= (cutoff or now()), EconomicRelationship.valid_from <= (cutoff or now())).limit(1)) is not None}


def save_relationship(db, body, principal):
    access.writer(db, principal, role="operator" if body.visibility == "workspace" else "analyst")
    access.node(db, body.subject_id)
    access.node(db, body.instrument_id, "instrument")
    if body.subject_id == body.instrument_id:
        raise HTTPException(422, "An economic relationship needs distinct driver and affected records")
    old, digest = metrics.retry(db, EconomicRelationship, body, principal)
    if old:
        return relationship_view(db, old)
    cited(db, body.evidence_ids, shared=body.visibility == "workspace")
    previous = predecessor(db, EconomicRelationship, body.previous_id, principal,
        {"subject_id": body.subject_id, "instrument_id": body.instrument_id, "visibility": body.visibility})
    definition = body.model_dump(mode="json", include={"driver", "mechanism", "channel", "direction", "horizon_months", "sensitivity"})
    row = EconomicRelationship(id=new_id("ecr"), record_id=previous.record_id if previous else new_id("eco"),
        **body.model_dump(exclude={*definition, "idempotency_key"}), definition=definition,
        recorded_at=now(), owner_id=principal.user_id, idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(row)
    db.flush()
    return relationship_view(db, row)


def require_relationship_sources(db, row):
    if row is None:
        raise HTTPException(404, "Economic relationship is unavailable")
    if row.visibility == 'private':
        from services.evidence.access import require_current_sources
        for identifier in row.evidence_ids:
            require_current_sources(db, access.evidence(db, identifier))


def require_assessment_sources(db, row):
    if row is None:
        raise HTTPException(404, "Fund assessment is unavailable")
    if row.visibility != 'private':
        return
    from services.evidence.access import require_current_sources
    for identifier in row.evidence_ids:
        require_current_sources(db, access.evidence(db, identifier))
    if row.relationship_id:
        require_relationship_sources(db, db.get(EconomicRelationship, row.relationship_id))
    if row.comparison_id:
        comparison = db.get(ExpectationComparison, row.comparison_id)
        if comparison is None:
            raise HTTPException(404, 'Private assessment comparison is unavailable')
        metrics.comparison_view(db, comparison, now())


def assessment_view(db, row, cutoff=None):
    require_assessment_sources(db, row)
    return {key: getattr(row, key) for key in ("id", "record_id", "previous_id", "fund_id", "finding_id", "instrument_id",
        "relationship_id", "published_assumption_id", "comparison_id", "assessment", "evidence_ids", "recorded_at", "owner_id", "visibility")} | {
        "superseded": db.scalar(select(FundFindingAssessment.id).where(FundFindingAssessment.previous_id == row.id,
            FundFindingAssessment.recorded_at <= (cutoff or now())).limit(1)) is not None}


def save_assessment(db, body, principal):
    shared = body.visibility == "workspace"
    access.writer(db, principal, role="operator" if shared else "analyst")
    access.node(db, body.fund_id, "fund")
    access.node(db, body.instrument_id, "instrument")
    item = finding(db, body.finding_id, now(), shared=shared)
    old, digest = metrics.retry(db, FundFindingAssessment, body, principal)
    if old:
        return assessment_view(db, old)
    cited(db, body.evidence_ids, shared=shared)
    if body.relationship_id:
        relationship = db.get(EconomicRelationship, body.relationship_id)
        if relationship is None or relationship.instrument_id != body.instrument_id or relationship.subject_id not in item.entities:
            raise HTTPException(422, "The economic relationship must connect a named finding subject to the selected instrument")
        if shared and relationship.visibility != "workspace":
            raise HTTPException(422, "A shared assessment requires a shared economic relationship")
        require_relationship_sources(db, relationship)
        if relationship.valid_from > now() or (relationship.valid_to and relationship.valid_to <= now()):
            raise HTTPException(422, "The selected economic relationship is not currently valid")
        if db.scalar(select(EconomicRelationship.id).where(EconomicRelationship.previous_id == relationship.id,
                EconomicRelationship.valid_from <= now())):
            raise HTTPException(409, "Select the current economic relationship revision")
    elif body.instrument_id not in item.entities:
        from services.kg.queries import instrument_id
        if not any(isinstance(path.get("ticker"), str) and instrument_id(path["ticker"]) == body.instrument_id for path in item.exposure_paths):
            raise HTTPException(422, "An indirect assessment needs an explicit relationship from a named finding subject")
    if body.published_assumption_id:
        assumption = db.get(PublishedInvestmentReview, body.published_assumption_id)
        if assumption is None or assumption.kind != "assumption" or assumption.fund_id != body.fund_id:
            raise HTTPException(422, "Select an approved assumption for this fund")
    if body.comparison_id:
        comparison = db.get(ExpectationComparison, body.comparison_id)
        expected = db.get(ExpectationRevision, comparison.expectation_id) if comparison else None
        if shared or comparison is None or not comparison.result.get("compatible") or expected is None or (
                expected.fund_id, expected.entity_id) != (body.fund_id, body.instrument_id):
            raise HTTPException(422, "Expectation comparisons are private and must match this fund and instrument exactly")
        metrics.comparison_view(db, comparison, now())
    previous = predecessor(db, FundFindingAssessment, body.previous_id, principal,
        {"fund_id": body.fund_id, "finding_id": body.finding_id, "instrument_id": body.instrument_id, "visibility": body.visibility})
    assessment = body.model_dump(mode="json", include={"input_direction", "effect", "material_invalidation", "catalyst_due_at", "novelty", "feedback", "rationale"})
    row = FundFindingAssessment(id=new_id("ffa"), record_id=previous.record_id if previous else new_id("far"),
        **body.model_dump(exclude={*assessment, "idempotency_key"}), assessment=assessment,
        recorded_at=now(), owner_id=principal.user_id, idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(row)
    db.flush()
    return assessment_view(db, row)


def current_policy(db, fund_id, cutoff):
    return db.scalar(select(FundRelevancePolicy).where(FundRelevancePolicy.fund_id == fund_id,
        FundRelevancePolicy.recorded_at <= cutoff).order_by(FundRelevancePolicy.recorded_at.desc(), FundRelevancePolicy.id.desc()).limit(1))


def policy_view(row):
    return {key: getattr(row, key) for key in ("id", "previous_id", "fund_id", "material_weight", "significant_relative_change",
        "urgent_days", "rationale", "authored_by", "recorded_at")} if row else {
        "id": None, "rule_version": "fund-relevance/v1", "material_weight": Decimal("0.03"), "significant_relative_change": Decimal("0.10"),
        "urgent_days": 30, "rationale": "Baseline review rules; thresholds have not been calibrated against pilot labels."}


def save_policy(db, body, principal):
    access.writer(db, principal, role="operator", permission="console:manage_knowledge")
    access.node(db, body.fund_id, "fund")
    digest = sha256(body.model_dump(mode="json"))
    existing = db.scalar(select(FundRelevancePolicy).where(FundRelevancePolicy.authored_by == principal.user_id,
        FundRelevancePolicy.idempotency_key == body.idempotency_key))
    if existing:
        if existing.request_hash != digest:
            raise HTTPException(409, "Request key was already used for a different policy")
        return policy_view(existing)
    db.scalar(select(Node).where(Node.id == body.fund_id).with_for_update())
    current = current_policy(db, body.fund_id, now())
    if body.previous_id != (current.id if current else None):
        raise HTTPException(409, "The fund relevance policy changed; reload before saving")
    row = FundRelevancePolicy(id=new_id("frp"), **body.model_dump(exclude={"idempotency_key"}), authored_by=principal.user_id,
        recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(row)
    db.flush()
    return policy_view(row)
