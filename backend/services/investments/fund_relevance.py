"""Deterministic per-fund review priority over explicit, point-in-time inputs."""
from datetime import timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select

from db.investment_metric_models import ExpectationComparison, ExpectationRevision, MetricObservation
from db.investment_models import PortfolioSnapshot
from db.investment_relevance_models import EconomicRelationship, FundFindingAssessment, FundFindingImpact
from db.investment_review_models import PublishedInvestmentReview
from db.kg_models import Node
from db.types import new_id, now, sha256
from services.investments import access, conditions, economic, metrics, report_retention, reviews
from services.investments.relevance import finding_direction
from services.kg.queries import instrument_id
from services.portfolio.imports import latest_snapshot, snapshot_positions, snapshot_view
from services.workflow.clock import parse_dt

RULE_VERSION = "fund-relevance/v1"
ORDER = {"critical": 0, "high": 1, "medium": 2, "unknown": 3, "low": 4}


def combine(directions):
    values = set(directions) - {"unknown"}
    if not values:
        return "unknown"
    if "mixed" in values or len(values) > 1:
        return "mixed"
    return next(iter(values))


def propagate(source, relationship):
    if "unknown" in (source, relationship):
        return "unknown"
    if "neutral" in (source, relationship):
        return "neutral"
    if "mixed" in (source, relationship):
        return "mixed"
    return "positive" if source == relationship else "negative"


def latest_records(rows):
    current = {}
    for row in rows:
        if row.record_id not in current:
            current[row.record_id] = row
    return list(current.values())


def context(db, fund_id, cutoff, *, snapshot_id=None, shared=True):
    fund = access.node(db, fund_id, "fund")
    if snapshot_id:
        snapshot = db.get(PortfolioSnapshot, snapshot_id)
        if snapshot is None or snapshot.fund_id != fund_id or snapshot.effective_at > cutoff or snapshot.recorded_at > cutoff:
            raise HTTPException(422, "Select an eligible accepted snapshot for this fund and knowledge cutoff")
    else:
        snapshot = latest_snapshot(db, fund_id, effective_at=cutoff, knowledge_cutoff=cutoff)
    policy = economic.current_policy(db, fund_id, cutoff)
    query = select(EconomicRelationship).where(EconomicRelationship.recorded_at <= cutoff, EconomicRelationship.valid_from <= cutoff)
    if shared:
        query = query.where(EconomicRelationship.visibility == "workspace")
    rows = list(db.scalars(query.order_by(EconomicRelationship.recorded_at.desc(), EconomicRelationship.id.desc()).limit(3001)))
    if len(rows) > 3000:
        raise HTTPException(422, "Relationship coverage exceeds this evaluation limit; use a narrower configured coverage set")
    relations = [row for row in latest_records(rows) if row.valid_to is None or row.valid_to > cutoff]
    visible_relations = report_retention.visible(relations, lambda row: (economic.require_relationship_sources(db, row), row)[1])
    return {"fund": fund, "snapshot": snapshot, "positions": {row.instrument_id: row for row in snapshot_positions(db, snapshot)} if snapshot else {},
        "coverage": snapshot_view(db, snapshot, knowledge_cutoff=cutoff).coverage.model_dump(mode="json") if snapshot else None,
        "policy": economic.policy_view(policy), "relationships": visible_relations, "shared": shared, "cutoff": cutoff,
        "unavailable_relationship_subjects": {row.subject_id for row in relations if row not in visible_relations}}


def eligible_assessments(db, finding_id, ctx):
    query = select(FundFindingAssessment).where(FundFindingAssessment.fund_id == ctx["fund"].id,
        FundFindingAssessment.finding_id == finding_id, FundFindingAssessment.recorded_at <= ctx["cutoff"])
    if ctx["shared"]:
        query = query.where(FundFindingAssessment.visibility == "workspace")
    rows = list(db.scalars(query.order_by(FundFindingAssessment.recorded_at.desc(), FundFindingAssessment.id.desc()).limit(501)))
    if len(rows) > 500:
        raise HTTPException(422, "Assessment coverage exceeds this evaluation limit; reconcile the finding's assessments")
    current = latest_records(rows)
    visible = report_retention.visible(current, lambda row: (economic.require_assessment_sources(db, row), row)[1])
    ctx['assessment_sources_unavailable'] = len(visible) != len(current)
    return visible


def comparison_change(db, identifier, instrument, ctx):
    if ctx["shared"]:
        return None
    row = db.get(ExpectationComparison, identifier)
    if row is None or row.recorded_at > ctx["cutoff"] or not row.result.get("compatible") or not row.result.get("is_prior_expectation"):
        return None
    expected = db.get(ExpectationRevision, row.expectation_id)
    observation = db.get(MetricObservation, row.observation_id)
    if expected is None or observation is None or (expected.fund_id, expected.entity_id) != (ctx["fund"].id, instrument):
        return None
    if db.scalar(select(MetricObservation.id).where(MetricObservation.supersedes_id == observation.id,
            MetricObservation.recorded_at <= ctx["cutoff"], MetricObservation.available_at <= ctx["cutoff"]).limit(1)):
        return None
    if not conditions.source(db, observation.evidence_id, ctx["cutoff"], 36500):
        return None
    value = row.result.get("relative_delta")
    return Decimal(value) if value is not None else None


def compute(db, identifier, ctx):
    from services.investments import llm_relevance
    if llm_relevance.enabled(db):
        return llm_relevance.retained(db, identifier, ctx)
    cutoff, shared = ctx["cutoff"], ctx["shared"]
    item = economic.finding(db, identifier, cutoff, shared=shared)
    snapshot = ctx["snapshot"]
    assumptions, assessments = [], eligible_assessments(db, identifier, ctx)
    relations = [row for row in ctx["relationships"] if row.subject_id in item.entities]
    relation_map = {row.id: row for row in relations}
    candidates = {}
    limitations = ["Review priority is a deterministic workflow rule, separate from evidence verification and predictive confidence.",
        "Economic links and assessments are attributable analyst judgments; numerical sensitivities are not converted into return forecasts.",
        "Only named finding subjects and configured economic relationships are evaluated. Source counts do not increase review priority."]
    private_sources_unavailable = bool(set(item.entities) & ctx.get('unavailable_relationship_subjects', set()) or ctx.get('assessment_sources_unavailable'))
    if private_sources_unavailable:
        limitations.append('Some private economic research is unavailable under current source access. Its contents are excluded; relevance coverage is incomplete.')
    if snapshot is None:
        limitations.append("No eligible accepted holdings snapshot; fund exposure and materiality are unknown.")
    elif snapshot.scope == "partial_disclosure":
        limitations.append("Holdings are a partial disclosure; absence from the known sleeve does not establish an off-portfolio exposure.")
    if ctx["coverage"] and ctx["coverage"]["freshness_status"] == "stale":
        limitations.append("Holdings are stale; review their currency before relying on material position sizes.")
    sample = bool(snapshot and snapshot.sample)
    policy = ctx["policy"]
    evidence = set()

    def candidate(instrument):
        if instrument not in candidates:
            node = db.get(Node, instrument)
            position = ctx["positions"].get(instrument)
            held = bool(position and position.weight != 0)
            state = "held" if held else "off_portfolio" if snapshot and (position or snapshot.scope == "complete_snapshot") else "unknown"
            candidates[instrument] = {"instrument_id": instrument, "instrument_name": node.name if node else instrument,
                "holding_status": state, "weight": str(position.weight) if position else "0" if state == "off_portfolio" else None,
                "directions": [], "mechanisms": [], "assessment_ids": [], "reasons": [], "review_priority": "medium" if held else "low" if state == "off_portfolio" else "unknown"}
        return candidates[instrument]

    # Direct classifications are retained as declared finding effects, not
    # silently upgraded into independently verified economic sensitivities.
    direct = {identifier for identifier in item.entities if identifier in ctx["positions"]}
    for path in item.exposure_paths or []:
        ticker = path.get("ticker")
        if not isinstance(ticker, str) or not ticker:
            continue
        target = instrument_id(ticker)
        node = db.get(Node, target)
        if node is None or node.kind != "instrument":
            continue
        direct.add(target)
        direction = {"up": "positive", "down": "negative"}.get(finding_direction(item.exposure_paths, ticker), finding_direction(item.exposure_paths, ticker))
        candidate(target)["directions"].append(direction)
    for subject in item.entities:
        node = db.get(Node, subject)
        if node and node.kind == "instrument":
            direct.add(subject)
    for target in direct:
        value = candidate(target)
        if not value["directions"]:
            value["directions"].append("unknown")
        value["reasons"].append("The finding names this instrument or declares an exposure path; the direction is retained as a finding classification.")

    for relation in relations:
        value = candidate(relation.instrument_id)
        supported = all(conditions.source(db, eid, cutoff, 36500, shared=shared) for eid in relation.evidence_ids)
        value["mechanisms"].append({"relationship_id": relation.id, "subject_id": relation.subject_id,
            **relation.definition, "evidence_ids": relation.evidence_ids if supported else [], "source_eligible": supported})
        if supported:
            evidence.update(relation.evidence_ids)
            sample = sample or any(metrics.sample_evidence(db, access.evidence(db, eid)) for eid in relation.evidence_ids)
        value["reasons"].append("A configured economic relationship connects a named finding subject to this instrument; an unassessed driver direction remains unknown.")

    priority_facts, novelty = [], []
    for assessment in assessments:
        value = candidate(assessment.instrument_id)
        value["assessment_ids"].append(assessment.id)
        data = assessment.assessment
        eligible = all(conditions.source(db, eid, cutoff, 36500, shared=shared) for eid in assessment.evidence_ids)
        relationship = relation_map.get(assessment.relationship_id) if assessment.relationship_id else None
        if assessment.relationship_id and (relationship is None or not all(
                conditions.source(db, eid, cutoff, 36500, shared=shared) for eid in relationship.evidence_ids)):
            eligible = False
        if not eligible:
            value["directions"].append("unknown")
            value["reasons"].append("An assessment depends on unavailable source evidence or an economic relationship revision that is no longer current.")
            continue
        evidence.update(assessment.evidence_ids)
        novelty.append(data["novelty"])
        sample = sample or any(metrics.sample_evidence(db, access.evidence(db, eid)) for eid in assessment.evidence_ids)
        direction = propagate(data["input_direction"], relationship.definition["direction"]) if relationship else data["input_direction"]
        value["directions"].append(direction)
        assumption = db.get(PublishedInvestmentReview, assessment.published_assumption_id) if assessment.published_assumption_id else None
        if assumption and (assumption.kind != "assumption" or assumption.fund_id != ctx["fund"].id or assumption.published_at > cutoff):
            assumption = None
        current_assumption = False
        if assumption:
            current_assumption = db.scalar(select(PublishedInvestmentReview.id).where(PublishedInvestmentReview.record_id == assumption.record_id,
                PublishedInvestmentReview.kind == "assumption", PublishedInvestmentReview.published_at <= cutoff)
                .order_by(PublishedInvestmentReview.published_at.desc(), PublishedInvestmentReview.id.desc()).limit(1)) == assumption.id
            assumptions.append({"id": assumption.id, "record_id": assumption.record_id, "title": assumption.payload["title"],
                "thesis_id": assumption.payload.get("thesis_id"), "importance": assumption.payload.get("importance"),
                "effect": data["effect"], "material_invalidation": data["material_invalidation"], "assessment_id": assessment.id,
                "rationale": data["rationale"], "owner_id": assessment.owner_id, "visibility": assessment.visibility,
                "current_revision": current_assumption})
        held = value["holding_status"] == "held"
        material = held and abs(Decimal(value["weight"])) >= Decimal(str(policy["material_weight"]))
        fresh = ctx["coverage"] and ctx["coverage"]["freshness_status"] == "current"
        fired = []
        if held and data["material_invalidation"] and assumption and current_assumption and assumption.payload.get("importance") == "critical":
            fired.append(("critical" if material and fresh else "high", "material_assumption_challenge",
                "A human assessment flags material invalidation of a critical approved assumption linked to a known holding."))
        change = comparison_change(db, assessment.comparison_id, assessment.instrument_id, ctx) if assessment.comparison_id else None
        if held and change is not None and abs(change) >= Decimal(str(policy["significant_relative_change"])):
            fired.append(("high", "significant_expectation_change", "A compatible private expectation comparison exceeds the configured absolute relative-change threshold."))
        due = parse_dt(data.get("catalyst_due_at"))
        if held and data["effect"] == "unresolved" and due and due <= cutoff + timedelta(days=policy["urgent_days"]):
            fired.append(("high", "unresolved_catalyst_due", "An explicitly unresolved catalyst is overdue or within the configured review horizon; this does not establish failure."))
        if held and data["feedback"] == "raise_review":
            fired.append(("high", "human_requested_review", "An attributable human assessment explicitly requests a raised review priority."))
        for priority, rule, reason in fired:
            if ORDER[priority] < ORDER[value["review_priority"]]:
                value["review_priority"] = priority
            value["reasons"].append(reason)
            priority_facts.append({"rule": rule, "priority": priority, "assessment_id": assessment.id,
                "instrument_id": assessment.instrument_id, "snapshot_id": snapshot.id if snapshot else None,
                "known_weight": value["weight"], "material_weight_threshold": str(policy["material_weight"]),
                "compatible_relative_change": str(change) if change is not None else None,
                "novelty": data["novelty"], "reason": reason})
        value["reasons"].append(data["rationale"])

    for value in candidates.values():
        value["direction"] = combine(value.pop("directions"))
        weight = Decimal(value["weight"]) if value["weight"] is not None else None
        value["fund_direction"] = propagate(value["direction"], "negative" if weight is not None and weight < 0 else "positive") if weight else "unknown"
        value["reasons"] = list(dict.fromkeys(value["reasons"]))
        if value["holding_status"] == "held" and not any(fact["instrument_id"] == value["instrument_id"] for fact in priority_facts):
            value["reasons"].append("A known holding is connected to the development; no stronger validated review rule fired.")
    values = sorted(candidates.values(), key=lambda value: (ORDER[value["review_priority"]], value["instrument_name"]))
    priority_facts.sort(key=lambda value: (ORDER[value["priority"]], value["instrument_id"], value["assessment_id"]))
    priority = min((value["review_priority"] for value in values), key=lambda key: ORDER[key], default="unknown")
    if snapshot is None:
        priority = "unknown"
    status = "known_exposure" if any(value["holding_status"] == "held" for value in values) else "unknown" if not values or any(
        value["holding_status"] == "unknown" for value in values) else "off_portfolio_candidate"
    reason = priority_facts[0]["reason"] if priority_facts else "A known holding is connected to this development." if status == "known_exposure" else (
        "Explicitly mapped instruments are outside this complete snapshot; retain the development for idea generation." if status == "off_portfolio_candidate" else
        "Eligible holdings or economic mappings are incomplete, so fund relevance remains unknown.")
    result = {"fund_id": ctx["fund"].id, "fund_name": ctx["fund"].name, "finding_id": item.id,
        "finding": {key: getattr(item, key) for key in ("id", "story_id", "revision", "claim", "status", "available_at")},
        "snapshot_id": snapshot.id if snapshot else None, "snapshot_effective_at": snapshot.effective_at if snapshot else None,
        "knowledge_cutoff": cutoff, "visibility": "workspace" if shared else "private", "status": status, "review_priority": priority,
        "direction": combine([value["fund_direction"] for value in values if value["holding_status"] == "held"]),
        "reason": reason, "novelty": "new" if "new" in novelty else "repeated" if novelty and all(value == "repeated" for value in novelty) else "unknown",
        "exposures": values, "affected_assumptions": assumptions, "rule_contributions": priority_facts,
        "policy": policy, "rule_version": RULE_VERSION, "coverage": ctx["coverage"], "sample_inputs": sample,
        "evidence_ids": sorted(evidence), "limitations": limitations, "private_sources_unavailable": private_sources_unavailable}
    result = reviews.json_value(result)
    result["input_hash"] = sha256({"fund": ctx["fund"].id, "snapshot": result["snapshot_id"], "finding": item.__dict__,
        "relationships": [row.id for row in relations], "assessments": [row.id for row in assessments],
        "policy": policy, "result": {key: value for key, value in result.items() if key != "knowledge_cutoff"}})
    return result


def freeze(db, body, principal):
    access.writer(db, principal, role="operator" if body.visibility == "workspace" else "analyst")
    old, digest = metrics.retry(db, FundFindingImpact, body, principal)
    if old:
        return impact_view(db, old)
    cutoff = now()
    ctx = context(db, body.fund_id, cutoff, snapshot_id=body.snapshot_id, shared=not body.include_private)
    result = compute(db, body.finding_id, ctx)
    if result["input_hash"] != body.expected_input_hash:
        raise HTTPException(409, "Relevance inputs or rule outcomes changed; refresh the preview before saving")
    row = FundFindingImpact(id=new_id("ffi"), **body.model_dump(exclude={"idempotency_key", "include_private", "expected_input_hash"}), policy_id=ctx["policy"]["id"],
        knowledge_cutoff=cutoff, recorded_at=now(), result=result, input_hash=result["input_hash"], owner_id=principal.user_id,
        idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(row)
    db.flush()
    return impact_view(db, row)


def impact_view(db, row):
    report_retention.require_available(db, row.result, row.visibility, artifact='Private fund relevance')
    if row.visibility == 'private':
        for exposure in row.result.get('exposures', []):
            for mechanism in exposure.get('mechanisms', []):
                economic.require_relationship_sources(db, db.get(EconomicRelationship, mechanism['relationship_id']))
            for identifier in exposure.get('assessment_ids', []):
                economic.require_assessment_sources(db, db.get(FundFindingAssessment, identifier))
    return {"id": row.id, "recorded_at": row.recorded_at, "owner_id": row.owner_id, "visibility": row.visibility, "result": row.result}
