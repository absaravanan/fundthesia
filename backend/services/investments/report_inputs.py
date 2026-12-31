"""Build a bounded, permission-checked frozen selection for an investment report."""
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException
from sqlalchemy import or_, select

from db.data_models import Evidence
from db.investment_assumption_models import AssumptionObservationCheck
from db.investment_monitor_models import MonitorDefinition, MonitorOccurrence, ResearchReviewItem
from db.investment_review_models import InvestmentDecision, InvestmentSubmission, PublishedInvestmentReview
from db.types import now, sha256
from services.evidence.snapshots import for_evidence
from services.investments import (
    assumption_checks,
    conditions,
    economic,
    fund_relevance,
    monitoring,
    reviews,
    workqueue,
)
from services.workspaces.runtime import resolved_settings


def shared_finding_ids():
    """Refine owner-scoped reads to exclude one's own personal runs.

    WorkspaceSession supplies the underlying cross-member privacy boundary;
    these ORM predicates only narrow that permitted set for shared report input.
    """
    from db.background_models import BackgroundTask
    from db.insight_models import Insight, Story
    from db.workflow_models import WorkflowRun
    linked = select(BackgroundTask.id).where(BackgroundTask.workflow_run_id == WorkflowRun.id).exists()
    runs = select(WorkflowRun.id).where(WorkflowRun.trigger != "agent", WorkflowRun.params["background_task_id"].astext.is_(None), ~linked)
    stories = select(Story.id).where(or_(Story.run_id.is_(None), Story.run_id.in_(runs)))
    return select(Insight.id).where(or_(Insight.run_id.is_(None), Insight.run_id.in_(runs)), Insight.story_id.in_(stories))


def audience(db, principal, identifier):
    definitions = resolved_settings(db, allow_archived=True)["audiences"]
    if identifier not in principal.audiences or not any(row["id"] == identifier and row["presentation"] == "investment" for row in definitions):
        raise HTTPException(403, "Choose an authorized investment research focus for this report")


def source_url(value):
    if not value:
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        host = parts.hostname if ":" not in parts.hostname else f"[{parts.hostname}]"
        host += f":{parts.port}" if parts.port else ""
        query = [(key, item) for key, item in parse_qsl(parts.query, keep_blank_values=True)
            if not any(secret in key.lower() for secret in ("token", "key", "secret", "password", "signature", "credential", "auth", "code"))]
        return urlunsplit((parts.scheme, host, parts.path, urlencode(query), ""))
    except ValueError:
        return None


def record(db, model, identifier, cutoff, *, time_field="recorded_at", shared=False):
    row = db.get(model, identifier)
    if row is None or getattr(row, time_field) > cutoff:
        raise HTTPException(404, "A selected input is unavailable at this knowledge cutoff")
    if shared and getattr(row, "visibility", "workspace") != "workspace":
        raise HTTPException(422, "Private inputs cannot enter a workspace report")
    return row


def same_fund(row, fund_id):
    if row.fund_id != fund_id:
        raise HTTPException(422, "Every selected input must belong to the report's chosen fund")


def quotes(db, identifiers, cutoff, *, shared):
    result, dependencies = [], []
    for identifier in dict.fromkeys(identifiers):
        evidence = db.get(Evidence, identifier)
        if evidence is None or evidence.created_at > cutoff or evidence.available_at is None or evidence.available_at > cutoff:
            raise HTTPException(422, "Selected evidence is unavailable at this cutoff")
        if shared and evidence.visibility != "workspace":
            raise HTTPException(422, "A shared report cannot inherit private source evidence")
        eligible = conditions.source(db, identifier, cutoff, 36500, shared=shared)
        if eligible is None:
            raise HTTPException(422, "Selected evidence no longer has eligible retained source support")
        if evidence.kind != "quote" or not isinstance(evidence.value, str):
            dependencies.append({"kind": "evidence", "id": identifier})
            continue
        source = for_evidence(db, evidence, as_of=cutoff)
        if source is None:
            raise HTTPException(422, "A selected quote has no retained source representation")
        result.append({"id": identifier, "value": evidence.value, "unit": evidence.unit,
            "source_title": source.title, "source_url": source_url(source.url), "available_at": evidence.available_at,
            "sample_inputs": eligible["sample_inputs"]})
        dependencies.append({"kind": "source", "id": identifier, "item_id": source.item_id, "content_hash": source.content_hash})
    return result, dependencies


def build(db, body, principal):
    cutoff, shared = body.knowledge_cutoff, body.visibility == "workspace"
    if cutoff > now():
        raise HTTPException(422, "The report knowledge cutoff cannot be in the future")
    audience(db, principal, body.audience)
    context = fund_relevance.context(db, body.fund_id, cutoff, snapshot_id=body.snapshot_id, shared=shared)
    from services.portfolio.imports import snapshot_view
    snapshot = snapshot_view(db, context["snapshot"], knowledge_cutoff=cutoff).model_dump(mode="json")
    inputs = {"title": body.title, "fund": {"id": body.fund_id, "name": context["fund"].name},
        "audience": body.audience, "visibility": body.visibility, "period_start": body.period_start,
        "knowledge_cutoff": cutoff, "snapshot": snapshot, "findings": [], "assumptions": [], "decisions": [],
        "observation_checks": [], "reviews": [], "occurrences": [], "actions": [action.model_dump(mode="json") for action in body.actions],
        "limitations": ["This report covers an explicit selection, not all workspace research or all fund risks.",
            "Financial observations and source claims retain their recorded provenance and human-review limitations.",
            "Approved selected quotations may lack a public source identifier; current source entitlement cannot be inferred from the frozen approved excerpt."],
        "sample_inputs": snapshot["coverage"]["sample_inputs"]}
    dependencies = [{"kind": "snapshot", "id": body.snapshot_id}]
    for identifier in body.finding_ids:
        finding = economic.finding(db, identifier, cutoff, shared=shared)
        source_quotes, sources = quotes(db, finding.evidence_ids, cutoff, shared=shared)
        relevance = fund_relevance.compute(db, identifier, context)
        frozen = {key: getattr(finding, key) for key in ("id", "story_id", "revision", "claim", "status", "available_at")}
        frozen.update(relevance=relevance, quotes=source_quotes, outside_period=finding.available_at < body.period_start)
        inputs["findings"].append(frozen)
        dependencies.extend([{"kind": "finding", "id": identifier, "story_id": finding.story_id,
            "revision": finding.revision, "digest": sha256(finding.__dict__)}, *sources])
        for exposure in relevance["exposures"]:
            dependencies.extend({"kind": "relationship", "id": mechanism["relationship_id"]} for mechanism in exposure["mechanisms"])
            dependencies.extend({"kind": "assessment", "id": assessment_id} for assessment_id in exposure["assessment_ids"])
        dependencies.append({"kind": "policy", "id": relevance["policy"]["id"] or "baseline"})
        inputs["sample_inputs"] = inputs["sample_inputs"] or relevance["sample_inputs"] or any(quote["sample_inputs"] for quote in source_quotes)
    for field, kind in (("assumption_ids", "assumption"), ("decision_ids", "decision")):
        for identifier in getattr(body, field):
            row = record(db, PublishedInvestmentReview, identifier, cutoff, time_field="published_at")
            same_fund(row, body.fund_id)
            if row.kind != kind:
                raise HTTPException(422, "The selected approved record has a different research type")
            frozen = {"id": row.id, "record_id": row.record_id, "source_kind": "approved_workspace_record", "payload": row.payload,
                "evidence": row.evidence_snapshot, "authored_by": row.authored_by, "approved_by": row.approved_by, "published_at": row.published_at}
            inputs["assumptions" if kind == "assumption" else "decisions"].append(frozen)
            inputs["sample_inputs"] = inputs["sample_inputs"] or bool(row.payload.get("sample_inputs"))
            dependencies.append({"kind": "publication", "id": row.id, "record_id": row.record_id, "research_kind": row.kind})
    for identifier in body.private_decision_ids:
        row = record(db, InvestmentDecision, identifier, cutoff)
        same_fund(row, body.fund_id)
        if shared or row.owner_id != principal.user_id:
            raise HTTPException(422, "Only your private report can include your original decision drafts")
        source_quotes, sources = quotes(db, row.evidence_ids, cutoff, shared=False)
        payload = reviews.revision_view(db, row)
        inputs["decisions"].append({"id": row.id, "record_id": row.record_id, "source_kind": "private_unapproved_draft",
            "payload": payload, "evidence": source_quotes, "authored_by": row.owner_id, "recorded_at": row.recorded_at})
        dependencies.extend([{"kind": "private_decision", "id": row.id}, *sources])
        inputs["sample_inputs"] = inputs["sample_inputs"] or bool(payload.get("sample_inputs")) or any(quote["sample_inputs"] for quote in source_quotes)
    for identifier in body.approved_selection_ids:
        row = record(db, InvestmentSubmission, identifier, cutoff)
        same_fund(row, body.fund_id)
        if shared or row.decision_id is None or reviews.state(db, row, cutoff) != "approved":
            raise HTTPException(422, "Select an accessible approved decision selection for a private report")
        history = reviews.events(db, row.id, cutoff)
        inputs["decisions"].append({"id": row.id, "record_id": row.payload["record_id"], "source_kind": "approved_participant_selection",
            "payload": row.payload, "evidence": reviews.public_evidence(row.evidence_snapshot), "authored_by": row.owner_id, "recorded_at": row.recorded_at})
        dependencies.append({"kind": "approved_selection", "id": row.id, "event_ids": [event.id for event in history]})
        inputs["sample_inputs"] = inputs["sample_inputs"] or bool(row.payload.get("sample_inputs"))
    for identifier in body.observation_check_ids:
        row = record(db, AssumptionObservationCheck, identifier, cutoff, shared=shared)
        same_fund(row, body.fund_id)
        if row.published_assumption_id not in body.assumption_ids:
            raise HTTPException(422, "Include the approved assumption underlying each selected observation check")
        frozen = assumption_checks.view(db, row, cutoff, include_review_item=False)
        source_quotes, sources = quotes(db, row.result["evidence_ids"], cutoff, shared=shared)
        inputs["observation_checks"].append({key: value for key, value in frozen.items() if key != "review_item"} | {"quotes": source_quotes})
        dependencies.extend([{"kind": "observation_check", "id": row.id}, *sources])
        inputs["sample_inputs"] = inputs["sample_inputs"] or row.result["sample_inputs"]
    review_map = {}
    for identifier in body.review_item_ids:
        row = record(db, ResearchReviewItem, identifier, cutoff, shared=shared)
        same_fund(row, body.fund_id)
        frozen = workqueue.project(db, row, cutoff)
        source_quotes, sources = quotes(db, row.evidence_ids, cutoff, shared=shared)
        frozen["quotes"] = source_quotes
        review_map[row.id] = frozen
        inputs["reviews"].append(frozen)
        dependencies.extend([{"kind": "review_item", "id": row.id, "revision": frozen["revision"]}, *sources])
        inputs["sample_inputs"] = inputs["sample_inputs"] or any(quote["sample_inputs"] for quote in source_quotes)
    for identifier in body.occurrence_ids:
        row = record(db, MonitorOccurrence, identifier, cutoff, shared=shared)
        monitor = record(db, MonitorDefinition, row.monitor_id, cutoff, shared=shared)
        same_fund(monitor, body.fund_id)
        frozen = monitoring.occurrence_view(db, row, cutoff)
        frozen["monitor_title"] = monitor.title
        source_quotes, sources = quotes(db, frozen["evaluation"]["result"]["evidence_ids"], cutoff, shared=shared)
        frozen["quotes"] = source_quotes
        inputs["occurrences"].append(frozen)
        dependencies.extend([{"kind": "occurrence", "id": row.id, "history_ids": [event["id"] for event in frozen["history"]]}, *sources])
        inputs["sample_inputs"] = inputs["sample_inputs"] or frozen["evaluation"]["result"]["sample_inputs"]
    blockers = []
    action_map = {action.finding_id: action for action in body.actions}
    for finding in inputs["findings"]:
        action = action_map.get(finding["id"])
        if action is None:
            if finding["relevance"]["review_priority"] != "low":
                blockers.append({"finding_id": finding["id"], "reason": "Select an accountable decision or a finding-linked review; a resolved no-action review is also valid"})
            continue
        if action.kind == "review_item":
            review = review_map.get(action.record_id)
            if not review or review["finding_id"] != finding["id"]:
                blockers.append({"finding_id": finding["id"], "reason": "The selected review must be included and explicitly linked to this finding"})
            elif review["status"] == "open" and not review["assignee_active"]:
                blockers.append({"finding_id": finding["id"], "reason": "The open review needs a current writable assignee"})
            elif review["status"] == "resolved" and review["resolution"] not in ("no_action", "published_decision", "approved_submission", "follow_up"):
                blockers.append({"finding_id": finding["id"], "reason": "The resolved review needs an attributable decision, follow-up, or no-action rationale"})
            elif review["status"] == "resolved" and not resolved_action_eligible(db, review, body.fund_id, cutoff, shared=shared):
                blockers.append({"finding_id": finding["id"], "reason": "The review's linked decision or follow-up is not eligible at this report cutoff"})
        else:
            selected = {"approved_decision": body.decision_ids, "private_decision": body.private_decision_ids, "approved_selection": body.approved_selection_ids}[action.kind]
            if action.record_id not in selected:
                blockers.append({"finding_id": finding["id"], "reason": "Include the decision record named by this action association"})
    for action in body.actions:
        if action.kind == "private_decision" and shared:
            raise HTTPException(422, "Private decision actions cannot enter a shared report")
    if body.previous_report_id:
        from db.investment_report_models import InvestmentReport
        previous = record(db, InvestmentReport, body.previous_report_id, now(), shared=shared)
        if (previous.fund_id, previous.visibility, previous.audience) != (body.fund_id, body.visibility, body.audience) or (
                previous.visibility == "private" and previous.owner_id != principal.user_id):
            raise HTTPException(422, "A report revision retains its fund, audience and visibility; private reports remain author-only")
    from services.investments.report_model_inputs import freeze
    freeze(db, body, inputs, dependencies)
    from services.investments.report_performance import freeze as freeze_performance
    freeze_performance(db, body, inputs, dependencies)
    inputs = reviews.json_value(inputs)
    dependencies = list({sha256(value): value for value in reviews.json_value(dependencies)}.values())
    return inputs, dependencies, blockers


def resolved_action_eligible(db, review, fund_id, cutoff, *, shared):
    kind, identifier = review["resolution"], review["resolution_id"]
    if kind == "no_action":
        return bool(review["resolution_reason"])
    if kind == "published_decision":
        row = db.get(PublishedInvestmentReview, identifier)
        return bool(row and row.kind == "decision" and row.fund_id == fund_id and row.published_at <= cutoff)
    if kind == "approved_submission":
        row = db.get(InvestmentSubmission, identifier)
        return bool(not shared and row and row.decision_id and row.fund_id == fund_id and row.recorded_at <= cutoff and reviews.state(db, row, cutoff) == "approved")
    if kind == "follow_up":
        row = db.get(MonitorDefinition, identifier)
        return bool(row and row.fund_id == fund_id and row.recorded_at <= cutoff and (not shared or row.visibility == "workspace")
            and monitoring.lifecycle(db, row, cutoff)["state"] == "active")
    return False
