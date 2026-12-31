"""Deterministic condition evaluation over eligible immutable financial inputs."""
from datetime import timedelta
from decimal import Decimal, localcontext

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import select

from db.data_models import Evidence
from db.investment_metric_models import MetricObservation
from db.investment_monitor_models import EventObservation
from db.investment_review_models import PublishedInvestmentReview
from services.evidence.snapshots import for_evidence
from services.investments import access, metrics
from services.investments.contracts import DecimalValue
from services.investments.monitor_contracts import (
    ChangeCondition,
    Condition,
    EventCondition,
    GroupCondition,
    MetricSelector,
    ThesisCondition,
    ThresholdCondition,
)
from services.verify.quotes import normalise

CONDITION = TypeAdapter(Condition)


def describe(db, condition):
    """Explain the saved predicate without exposing an expression editor."""
    if isinstance(condition, GroupCondition):
        return f"{condition.kind.title()} of: " + "; ".join(describe(db, child) for child in condition.conditions)
    words = {"lt": "below", "lte": "at or below", "gt": "above", "gte": "at or above", "eq": "equal to", "ne": "different from"}
    if isinstance(condition, ThesisCondition):
        row = db.get(PublishedInvestmentReview, condition.published_assumption_id)
        if row and row.payload.get('event_expectation'):
            event = row.payload['event_expectation']
            return f"Recorded event {event['event_key']} {'matches' if condition.operator == 'eq' else 'differs from'} the frozen expected status {event['expected_status']} by {event['not_after']}"
        return f"Reported value {words[condition.operator]} the frozen point expectation in {row.payload.get('title', 'the approved assumption') if row else 'the unavailable approved assumption'}"
    if isinstance(condition, EventCondition):
        subject = access.node(db, condition.entity_id)
        return f"{subject.name}: {condition.event_key} recorded as {condition.expected_status}" + (f" effective no later than {condition.not_after.isoformat()}" if condition.not_after else "")
    subject = access.node(db, condition.metric.entity_id)
    metric = metrics.definition(db, condition.metric.metric_id)
    period = condition.metric.period
    basis = f"{condition.metric.source_kind.replace('_', ' ')}, {condition.metric.accounting_basis}, {condition.metric.consolidation_scope}"
    prefix = f"{subject.name}: {metric.name}, {period.start} to {period.end} ({basis})"
    if isinstance(condition, ChangeCondition):
        prefix += f", {condition.change_basis} change from {condition.baseline_period.start} to {condition.baseline_period.end}"
    return f"{prefix} {words[condition.operator]} {condition.threshold.value} {condition.threshold.currency or condition.threshold.unit}; rearm margin {condition.rearm_delta}"


def expand_thesis(db, condition, fund_id, cutoff=None):
    row = db.get(PublishedInvestmentReview, condition.published_assumption_id)
    if row is None or row.kind != "assumption" or row.fund_id != fund_id or (cutoff and row.published_at > cutoff):
        raise HTTPException(422, "Choose an approved workspace assumption for this fund")
    expected = row.payload.get("expectation")
    if row.payload.get('event_expectation'):
        if condition.operator not in ('eq', 'ne') or condition.rearm_delta:
            raise HTTPException(422, 'An event assumption supports Equal to or Different from, with no numeric rearm margin')
        return EventCondition(kind='dated_event', **row.payload['event_expectation']), row
    if not expected:
        raise HTTPException(422, "The approved assumption has no frozen financial expectation")
    selector = MetricSelector.model_validate({key: expected[key] for key in (
        "entity_id", "metric_id", "period", "accounting_basis", "consolidation_scope")}
        | {"currency": expected["value"].get("currency"), "source_kind": "reported"})
    threshold = DecimalValue.model_validate(expected["value"])
    return ThresholdCondition(kind="metric_threshold", metric=selector, operator=condition.operator,
        threshold=threshold, rearm_delta=condition.rearm_delta), row


def validate(db, condition, fund_id):
    if isinstance(condition, GroupCondition):
        for child in condition.conditions:
            validate(db, child, fund_id)
        return
    if isinstance(condition, ThesisCondition):
        expanded, _ = expand_thesis(db, condition, fund_id)
        validate(db, expanded, fund_id)
        return
    if isinstance(condition, EventCondition):
        access.node(db, condition.entity_id)
        return
    metric = metrics.definition(db, condition.metric.metric_id)
    access.node(db, condition.metric.entity_id)
    if metric.period_kind != condition.metric.period.kind:
        raise HTTPException(422, "The condition period differs from the metric definition")
    monetary = metric.unit in ("currency", "currency_per_share")
    if monetary != bool(condition.metric.currency):
        raise HTTPException(422, "Currency must be specified exactly for monetary metrics")
    expected_unit = "fraction" if isinstance(condition, ChangeCondition) and condition.change_basis == "relative" else metric.unit
    expected_currency = condition.metric.currency if expected_unit != "fraction" else None
    if condition.threshold.unit != expected_unit or condition.threshold.currency != expected_currency:
        raise HTTPException(422, "The threshold unit or currency differs from the selected calculation")


def outcome(status, reason, explanation, **values):
    return {"status": status, "reason": reason, "explanation": explanation,
        "input_ids": [], "evidence_ids": [], "rearm": False, "sample_inputs": False, **values}


def source(db, identifier, cutoff, max_age_days, *, shared=False, depth=0, seen=None, _budget=None):
    _budget = {"remaining": 50} if _budget is None else _budget
    if _budget["remaining"] <= 0:
        return None
    _budget["remaining"] -= 1
    seen = set(seen or ())
    if depth > 5 or len(seen) > 50 or identifier in seen:
        return None
    seen.add(identifier)
    evidence = db.get(Evidence, identifier)
    if evidence is None or evidence.available_at is None or evidence.available_at > cutoff or evidence.created_at > cutoff:
        return None
    if shared and evidence.visibility != "workspace":
        return None
    sample = bool((evidence.meta or {}).get("sample") or evidence.id.startswith("ev-smp"))
    if evidence.source_item_id:
        from db.platform_models import SourceItem
        current = db.get(SourceItem, evidence.source_item_id)
        if current is None or (current.updated_at <= cutoff and (current.meta or {}).get("deleted")):
            return None
        captured = for_evidence(db, evidence, as_of=cutoff)
        if captured is None or (captured.meta or {}).get("deleted"):
            return None
        if evidence.kind == "quote" and (not isinstance(evidence.value, str) or not normalise(evidence.value)
                                         or normalise(evidence.value) not in normalise(captured.text or "")):
            return None
        date = captured.published_at or evidence.available_at
        if date > cutoff or date < cutoff - timedelta(days=max_age_days):
            return None
        sample = sample or bool((captured.meta or {}).get("sample") or captured.item_id.startswith("smp_"))
        return {"evidence_id": evidence.id, "source_date": date, "sample_inputs": sample}
    if evidence.inputs:
        parents = [source(db, parent, cutoff, max_age_days, shared=shared, depth=depth + 1, seen=seen, _budget=_budget) for parent in evidence.inputs[:51]]
        if not parents or len(evidence.inputs) > 50 or any(parent is None for parent in parents):
            return None
        return {"evidence_id": evidence.id, "source_date": min(parent["source_date"] for parent in parents),
                "sample_inputs": sample or any(parent["sample_inputs"] for parent in parents)}
    return None


def metric_value(db, selector, cutoff, max_age_days, *, shared=False, resumed_after=None):
    superseded = select(MetricObservation.supersedes_id).where(MetricObservation.recorded_at <= cutoff,
        MetricObservation.available_at <= cutoff, MetricObservation.supersedes_id.is_not(None))
    if shared:
        superseded = superseded.where(MetricObservation.visibility == "workspace")
    query = select(MetricObservation).where(MetricObservation.entity_id == selector.entity_id,
        MetricObservation.metric_id == selector.metric_id, MetricObservation.recorded_at <= cutoff,
        MetricObservation.available_at <= cutoff, MetricObservation.id.not_in(superseded),
        MetricObservation.period == selector.period.model_dump(mode="json"),
        MetricObservation.accounting_basis == selector.accounting_basis,
        MetricObservation.consolidation_scope == selector.consolidation_scope,
        MetricObservation.currency == selector.currency, MetricObservation.source_kind == selector.source_kind)
    if shared:
        query = query.where(MetricObservation.visibility == "workspace")
    rows = list(db.scalars(query.order_by(MetricObservation.recorded_at.desc(), MetricObservation.id).limit(101)))
    if not rows:
        return outcome("unknown", "missing_observation", "No observation matches the exact metric, period, currency, source category, accounting basis, and consolidation scope.")
    ids = [row.id for row in rows]
    if len(rows) > 100:
        return outcome("unknown", "candidate_limit", "Too many unresolved observations match this period; reconcile the observations before evaluating.", input_ids=ids)
    if len({row.value for row in rows}) > 1:
        return outcome("unknown", "conflicting_observations", "Matching financial observations disagree. Record an explicit correction or reconcile the sources.", input_ids=ids)
    qualified = [(row, source(db, row.evidence_id, cutoff, max_age_days, shared=shared)) for row in rows]
    eligible = [(row, evidence) for row, evidence in qualified if evidence is not None]
    if not eligible:
        return outcome("unknown", "stale_or_unavailable_source", "Matching observations have stale or unavailable supporting source evidence.", input_ids=ids)
    if resumed_after and not any(row.recorded_at > resumed_after for row, _ in eligible):
        return outcome("unknown", "waiting_for_new_data", "This monitor was resumed or rearmed and is waiting for a newly recorded eligible observation.", input_ids=ids)
    return outcome("met", "observation_available", "An eligible financial observation is available.",
        value=eligible[0][0].value, input_ids=ids,
        evidence_ids=list(dict.fromkeys(row.evidence_id for row, _ in eligible)),
        sample_inputs=any(evidence["sample_inputs"] for _, evidence in eligible),
        limitations=["Values were entered from cited evidence and still require human investment review"])


def compare(value, operator, threshold):
    return {"lt": value < threshold, "lte": value <= threshold, "gt": value > threshold,
            "gte": value >= threshold, "eq": value == threshold, "ne": value != threshold}[operator]


def numeric_result(value, condition, inputs):
    target = condition.threshold.value
    met = compare(value, condition.operator, target)
    margin = condition.rearm_delta
    with localcontext() as ctx:
        ctx.prec = 60
        rearm = not met and (value >= target + margin if condition.operator in ("lt", "lte") else
                           value <= target - margin if condition.operator in ("gt", "gte") else True)
    return outcome("met" if met else "not_met", "numeric_comparison",
        f"Recorded value {value} {condition.threshold.unit} {condition.operator} threshold {target}: {'met' if met else 'not met'}.",
        input_ids=inputs["input_ids"], evidence_ids=inputs["evidence_ids"], sample_inputs=inputs["sample_inputs"],
        value=str(value), threshold=condition.threshold.model_dump(mode="json"), operator=condition.operator,
        rearm=bool(rearm), limitations=inputs.get("limitations", []))


def evaluate(db, condition, fund_id, cutoff, max_age_days, *, shared=False, resumed_after=None):
    if isinstance(condition, GroupCondition):
        children = [evaluate(db, child, fund_id, cutoff, max_age_days, shared=shared, resumed_after=resumed_after) for child in condition.conditions]
        statuses = [child["status"] for child in children]
        if condition.kind == "all":
            status = "not_met" if "not_met" in statuses else "unknown" if any(s != "met" for s in statuses) else "met"
            rearm = status == "not_met" and any(child["rearm"] for child in children)
        else:
            status = "met" if "met" in statuses else "unknown" if any(s != "not_met" for s in statuses) else "not_met"
            rearm = status == "not_met" and all(child["rearm"] for child in children)
        return outcome(status, "condition_group", f"The {condition.kind} condition group is {status.replace('_', ' ')}.",
            children=children, rearm=rearm, input_ids=sorted({identifier for child in children for identifier in child["input_ids"]}),
            evidence_ids=sorted({identifier for child in children for identifier in child["evidence_ids"]}),
            sample_inputs=any(child["sample_inputs"] for child in children))
    if isinstance(condition, ThesisCondition):
        try:
            expanded, publication = expand_thesis(db, condition, fund_id, cutoff)
        except HTTPException:
            return outcome("unknown", "assumption_unavailable", "The pinned approved assumption is unavailable at this cutoff.")
        result = evaluate(db, expanded, fund_id, cutoff, max_age_days, shared=shared, resumed_after=resumed_after)
        if isinstance(expanded, EventCondition) and condition.operator == 'ne' and result['status'] in ('met', 'not_met'):
            result['status'] = 'met' if result['status'] == 'not_met' else 'not_met'
            result['rearm'] = result['status'] == 'not_met'
            result['explanation'] = 'The cited event evidence ' + ('does not meet' if result['status'] == 'met' else 'meets') + ' the approved frozen status and deadline expectation.'
        result["input_ids"].append(publication.id)
        result["sample_inputs"] = result["sample_inputs"] or bool(publication.payload.get("sample_inputs"))
        result["pinned_assumption_id"] = publication.id
        return result
    if isinstance(condition, EventCondition):
        return event_result(db, condition, cutoff, max_age_days, shared=shared, resumed_after=resumed_after)
    actual = metric_value(db, condition.metric, cutoff, max_age_days, shared=shared, resumed_after=resumed_after)
    if actual["status"] == "unknown":
        return actual
    if isinstance(condition, ChangeCondition):
        baseline_selector = condition.metric.model_copy(update={"period": condition.baseline_period})
        baseline = metric_value(db, baseline_selector, cutoff, max_age_days, shared=shared)
        if baseline["status"] == "unknown":
            return outcome("unknown", "baseline_unavailable", "The change cannot be computed because the baseline observation is unavailable or conflicting.",
                input_ids=actual["input_ids"] + baseline["input_ids"], evidence_ids=actual["evidence_ids"] + baseline["evidence_ids"],
                sample_inputs=actual["sample_inputs"] or baseline["sample_inputs"])
        with localcontext() as ctx:
            ctx.prec = 60
            value = actual["value"] - baseline["value"]
            if condition.change_basis == "relative":
                if baseline["value"] == 0:
                    return outcome("unknown", "zero_baseline", "Relative change is undefined because the baseline value is zero.",
                        input_ids=actual["input_ids"] + baseline["input_ids"], evidence_ids=actual["evidence_ids"] + baseline["evidence_ids"],
                        sample_inputs=actual["sample_inputs"] or baseline["sample_inputs"])
                value = (value / abs(baseline["value"])).quantize(Decimal("0.000000000001"))
        actual["input_ids"] += baseline["input_ids"]
        actual["evidence_ids"] += baseline["evidence_ids"]
        actual["sample_inputs"] = actual["sample_inputs"] or baseline["sample_inputs"]
        return numeric_result(value, condition, actual)
    return numeric_result(actual["value"], condition, actual)


def event_result(db, condition, cutoff, max_age_days, *, shared=False, resumed_after=None):
    replaced = select(EventObservation.supersedes_id).where(EventObservation.recorded_at <= cutoff,
        EventObservation.supersedes_id.is_not(None))
    query = select(EventObservation).where(EventObservation.entity_id == condition.entity_id,
        EventObservation.event_key == condition.event_key, EventObservation.recorded_at <= cutoff,
        EventObservation.effective_at <= cutoff, EventObservation.id.not_in(replaced))
    if shared:
        replaced = replaced.where(EventObservation.visibility == "workspace")
        query = select(EventObservation).where(EventObservation.entity_id == condition.entity_id,
            EventObservation.event_key == condition.event_key, EventObservation.recorded_at <= cutoff,
            EventObservation.effective_at <= cutoff, EventObservation.id.not_in(replaced), EventObservation.visibility == "workspace")
    rows = list(db.scalars(query.order_by(EventObservation.recorded_at.desc()).limit(101)))
    if not rows:
        return outcome("unknown", "missing_event_evidence", "No eligible recorded event evidence is available. Absence of evidence does not prove the event failed.")
    if len(rows) > 100 or len({(row.event_status, row.effective_at) for row in rows}) > 1:
        return outcome("unknown", "conflicting_event_evidence", "Event observations conflict or need reconciliation; record an explicit correction.", input_ids=[row.id for row in rows])
    row = rows[0]
    supporting = source(db, row.evidence_id, cutoff, max_age_days, shared=shared)
    if supporting is None:
        return outcome("unknown", "event_source_unavailable", "The recorded event lacks eligible fresh source evidence.", input_ids=[row.id])
    if resumed_after and row.recorded_at <= resumed_after:
        return outcome("unknown", "waiting_for_new_data", "The resumed monitor is waiting for newly recorded event evidence.", input_ids=[row.id])
    met = row.event_status == condition.expected_status and (condition.not_after is None or row.effective_at <= condition.not_after)
    return outcome("met" if met else "not_met", "recorded_event_status",
        f"The cited event is recorded as {row.event_status} effective {row.effective_at.isoformat()}; the requested condition is {'met' if met else 'not met'}.",
        input_ids=[row.id], evidence_ids=[row.evidence_id], rearm=not met, sample_inputs=supporting["sample_inputs"],
        limitations=["Recorded event classifications require human review; the monitor does not interpret an arbitrary question"])
