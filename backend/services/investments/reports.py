"""Preview and preserve deterministic reports without passing live or unselected data to a writer."""
from fastapi import HTTPException
from sqlalchemy import select

from db.investment_report_models import InvestmentReport
from db.types import new_id, now, sha256
from services.investments import (
    access,
    report_dependencies,
    report_inputs,
    report_performance,
    report_render,
    report_retention,
    reviews,
)
from services.investments.report_contracts import InvestmentReportSelection


def frozen_inputs(db, body, principal, *, review_cutoff=None):
    access.writer(db, principal, capability_path="/intel/reports", role="operator" if body.visibility == "workspace" else "analyst")
    access.writer(db, principal)
    review_cutoff = review_cutoff or now()
    if body.knowledge_cutoff > review_cutoff or review_cutoff > now():
        raise HTTPException(422, "Report knowledge cutoff must not exceed the non-future workflow review clock")
    if body.previous_report_id:
        report_inputs.record(db, InvestmentReport, body.previous_report_id, review_cutoff, shared=body.visibility == "workspace")
    inputs, dependencies, blockers = report_inputs.build(db, body, principal)
    report_retention.require_available(db, {**inputs, "dependencies": dependencies}, body.visibility)
    dependency_status = report_dependencies.status(db, inputs, dependencies, review_cutoff, shared=body.visibility == "workspace")
    permissions = report_performance.authority(db, inputs)
    return {"export_allowed": permissions["export_allowed"], "permissions": permissions, "inputs": inputs,
        "dependencies": dependencies, "dependency_status": reviews.json_value(dependency_status), "blockers": blockers,
        "sharing": "Only this frozen selection will be saved privately for you." if body.visibility == "private" else "This frozen selection will be visible to members authorized for this report's investment research focus."}


def render_preview(body, frozen):
    text, verification = report_render.render(frozen["inputs"])
    digest = sha256([body.model_dump(mode="json"), frozen["inputs"], frozen["dependencies"],
        frozen["dependency_status"]["warnings"], frozen["blockers"], verification, frozen["permissions"]])
    return {**{key: value for key, value in frozen.items() if key != "permissions"},
        "body": text, "verification": verification, "preview_hash": digest}


def preview(db, body, principal):
    return render_preview(body, frozen_inputs(db, body, principal))


def save(db, body, principal):
    access.writer(db, principal, capability_path="/intel/reports", role="operator" if body.visibility == "workspace" else "analyst")
    access.writer(db, principal)
    values = body.model_dump(mode="json")
    digest = sha256(values)
    old = db.scalar(select(InvestmentReport).where(InvestmentReport.owner_id == principal.user_id, InvestmentReport.idempotency_key == body.idempotency_key))
    if old:
        compatible = {digest}
        # Empty additive selections retain retry compatibility with earlier schemas.
        if not body.performance_record_ids and not body.performance_windows:
            legacy = {key: value for key, value in values.items() if key not in ('performance_record_ids', 'performance_windows')}
            compatible.add(sha256(legacy))
            if not body.valuation_run_ids and not body.scenario_run_ids:
                compatible.add(sha256({key: value for key, value in legacy.items() if key not in ('valuation_run_ids', 'scenario_run_ids')}))
        if old.request_hash not in compatible:
            raise HTTPException(409, "Idempotency key was used for different report inputs")
    if old:
        return view(db, old, principal, now())
    selection = InvestmentReportSelection.model_validate(body.model_dump(exclude={"expected_preview_hash", "consent_shared_selection", "idempotency_key"}))
    prepared = preview(db, selection, principal)
    if prepared["preview_hash"] != body.expected_preview_hash:
        raise HTTPException(409, "Selected report inputs, permissions, or dependency status changed; preview again")
    if prepared["blockers"]:
        raise HTTPException(422, {"message": "Material findings need accountable actions before the report can be saved", "blockers": prepared["blockers"]})
    inputs = {**prepared["inputs"], "dependencies": prepared["dependencies"]}
    # Dependencies are part of the immutable input bundle. Render once more so
    # the verification manifest binds the complete saved bundle exactly.
    text, verification = report_render.render(inputs)
    row = InvestmentReport(id=new_id("ibr"), previous_report_id=body.previous_report_id,
        fund_id=body.fund_id, snapshot_id=body.snapshot_id, audience=body.audience, title=body.title,
        period_start=body.period_start, knowledge_cutoff=body.knowledge_cutoff, recorded_at=now(),
        inputs=inputs, body=text, verification=verification, content_hash=sha256([inputs, text, verification]),
        visibility=body.visibility, owner_id=principal.user_id, idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, "investment_reports")
    from services.investments.events import emit
    emit(db, "report.saved", row)
    return view(db, row, principal, now())


def get(db, identifier, principal, cutoff):
    cutoff = min(cutoff, now())
    row = db.get(InvestmentReport, identifier)
    if row is None or row.recorded_at > cutoff or row.audience not in principal.audiences:
        raise HTTPException(404, "Investment report not found at this cutoff")
    report_retention.require_available(db, row.inputs, row.visibility)
    report_performance.authority(db, row.inputs)
    return row


def brief(row):
    return {"id": row.id, "kind": "investment_brief", "title": row.title, "status": "saved", "audience": row.audience,
        "at": row.recorded_at.isoformat(), "period": f"{row.period_start.date()} – {row.knowledge_cutoff.date()}", "language": "en",
        "lint_ok": row.verification["ok"], "sample": row.inputs["sample_inputs"], "fund_id": row.fund_id,
        "visibility": row.visibility, "investment_report": True}


def list_briefs(db, principal, cutoff, *, fund_id=None, audience=None, since=None, limit=200):
    cutoff = min(cutoff, now())
    query = select(InvestmentReport).where(InvestmentReport.recorded_at <= cutoff, InvestmentReport.audience.in_(principal.audiences))
    if fund_id:
        query = query.where(InvestmentReport.fund_id == fund_id)
    if audience:
        query = query.where(InvestmentReport.audience == audience)
    if since:
        query = query.where(InvestmentReport.recorded_at >= since)
    result = []
    for row in db.scalars(query.order_by(InvestmentReport.recorded_at.desc()).limit(limit)):
        try:
            report_retention.require_available(db, row.inputs, row.visibility)
            report_performance.authority(db, row.inputs)
        except HTTPException as exc:
            if exc.status_code == 404:
                continue
            raise
        result.append(brief(row))
    return result


def view(db, row, principal, cutoff):
    cutoff = min(cutoff, now())
    if row.audience not in principal.audiences:
        raise HTTPException(404, "Investment report not found")
    report_retention.require_available(db, row.inputs, row.visibility)
    permissions = report_performance.authority(db, row.inputs)
    verification = row.verification
    valid = (verification.get("ok") and sha256(row.body) == verification.get("body_hash") and sha256(row.inputs) == verification.get("inputs_hash")
        and sha256([row.inputs, row.body, verification]) == row.content_hash and report_render.numeric_provenance_valid(row.inputs, row.body, verification))
    if not valid:
        raise HTTPException(409, "The saved report failed its frozen-input integrity check")
    status = report_dependencies.status(db, row.inputs, row.inputs["dependencies"], cutoff, shared=row.visibility == "workspace")
    return {**brief(row), "export_allowed": permissions["export_allowed"], "created_at": row.recorded_at, "body": row.body, "sections": {"fund_id": row.fund_id},
        "fund_id": row.fund_id, "snapshot_id": row.snapshot_id, "period_start": row.period_start, "knowledge_cutoff": row.knowledge_cutoff, "previous_report_id": row.previous_report_id,
        "visibility": row.visibility, "owner_id": row.owner_id, "inputs": row.inputs, "verification": verification,
        "content_hash": row.content_hash, "dependency_status": reviews.json_value(status),
        "insight_ids": [finding["id"] for finding in row.inputs["findings"]], "evidence_ids": [], "settled": [],
        "lint": {"ok": True, "problems": []}}


def markdown(db, row, principal, cutoff):
    cutoff = min(cutoff, now())
    report_performance.authority(db, row.inputs, export=True)
    result = view(db, row, principal, cutoff)
    warnings = result["dependency_status"]["warnings"]
    prefix = [f"Report recorded: {row.recorded_at.isoformat()}", f"Frozen knowledge cutoff: {row.knowledge_cutoff.isoformat()}",
        f"Visibility: {row.visibility}", f"Content fingerprint: {row.content_hash}"]
    if warnings:
        prefix.extend(["", f"Current dependency review as of {cutoff.isoformat()}:", *["> " + warning["message"] for warning in warnings]])
    return "\n".join(prefix) + "\n\n---\n\n" + row.body
