"""Conservative per-source completion proofs; never infer semantic outcomes from absence."""
from __future__ import annotations

from sqlalchemy import select, text

from db.insight_models import Extraction, Insight, Story, StoryItem, SuppressionLog
from db.platform_models import SourceItem
from db.types import sha256
from db.workflow_models import ItemStage, StepRun, WorkflowRun
from services.evidence.snapshots import as_of
from services.verify.ledger import insight_payload, payload_matches
from services.workflow.clock import Clock, parse_dt


def classify(selected, memberships, proofs, pending, global_failures):
    """Pure accounting: explicit failures override positive terminal proofs."""
    selected = list(dict.fromkeys(selected))
    completed, deferred, accepted = [], [], {}
    for iid in selected:
        stories = memberships.get(iid, [])
        proof = proofs.get(iid)
        if not proof and len(stories) == 1:
            proof = proofs.get(stories[0])
        failures = [*pending.get(iid, []), *[reason for sid in stories for reason in pending.get(sid, [])]]
        if global_failures or failures or not proof or (not proofs.get(iid) and len(stories) != 1):
            deferred.append(iid)
        else:
            completed.append(iid)
            accepted[iid] = proof
    return {"version": "source-completion/v1", "completed_item_ids": completed,
            "deferred_item_ids": deferred, "proofs": accepted,
            "pending": pending, "global_failures": global_failures}


def retrospective_delivery_matches(detail, *, clock, namespace, revision, payload_digest, selection_digest):
    """Exact operational receipt only; never infer suppression from missing alerts."""
    return (clock.mode == "retrospective" and namespace.startswith("replay:")
        and detail == {"version": "retrospective-delivery/v1", "delivery": "suppressed_retrospective",
            "namespace": namespace, "clock": clock.to_dict(), "revision": revision,
            "payload_digest": payload_digest, "selection_digest": selection_digest})


def account_run(db, run_id, selected, namespace):
    """Read current-run stage/unit receipts and immutable publication payload binding."""
    if db.get_bind().dialect.name == "postgresql":
        # Preserve scoped queries/proofs; avoid repeatedly compiling their
        # privacy predicates during this read-only accounting transaction.
        db.execute(text("SET LOCAL jit = off"))
    run = db.get(WorkflowRun, run_id)
    clock = Clock.from_dict(run.clock)
    steps = list(db.scalars(select(StepRun).where(StepRun.run_id == run_id)))
    stages = list(db.scalars(select(ItemStage).where(ItemStage.run_id == run_id,
                                                   ItemStage.namespace == namespace)))
    pairs = list(db.execute(select(StoryItem.item_id, Story).join(Story, Story.id == StoryItem.story_id)
                           .where(StoryItem.item_id.in_(selected), Story.namespace == namespace)))
    memberships, stories, pending, proofs, global_failures = {}, {}, {}, {}, []
    synthesis_pending = []
    for iid, story in pairs:
        memberships.setdefault(iid, []).append(story.id)
        stories[story.id] = story
    insights = list(db.scalars(select(Insight).where(Insight.story_id.in_(stories), Insight.namespace == namespace)))
    insight_story = {row.id: row.story_id for row in insights}
    known = set(selected) | set(stories)

    def fail(unit, reason):
        unit = insight_story.get(unit, unit)
        if unit not in known:
            global_failures.append(f"unmapped failure {unit}: {reason}")
        else:
            pending.setdefault(unit, []).append(reason)

    successful = {row.step for row in steps if row.status == "succeeded"}
    for row in steps:
        detail = row.detail or {}
        if row.status in ("failed", "abstained", "running"):
            global_failures.append(f"stage {row.step}: {row.status}")
        for entry in detail.get("pending") or []:
            if not isinstance(entry, dict):
                global_failures.append(f"unscoped pending in {row.step}")
            elif row.step == "analyse" and entry.get("unit") in ("investigation", "synthesis"):
                # Cross-source synthesis is a separate period obligation. Its
                # failure cannot revoke independently proven source research.
                synthesis_pending.append({"step_id": row.id, "step": row.step, **entry})
            else:
                fail(entry.get("unit"), f"{row.step}: {entry.get('reason', 'pending')}")
        for key in ("deferred_by_capacity", "over_cap", "pending_selection_capacity"):
            if detail.get(key):
                global_failures.append(f"{row.step}: {key}")
        attribution = detail.get("attribution") or {}
        if attribution.get("pending"):
            ids = attribution.get("pending_item_ids")
            if (isinstance(ids, list) and len(set(ids)) == len(ids) == attribution["pending"]
                    and all(iid in selected for iid in ids)):
                for iid in ids:
                    fail(iid, f"{row.step}: unresolved attribution")
            else:
                global_failures.append(f"{row.step}: unresolved attribution")
        for entry in detail.get("reader_deferred_sources") or []:
            fail(entry.get("item_id") if isinstance(entry, dict) else entry, "reader source deferred")
        if row.status == "succeeded":
            for iid, disposition in ((detail.get("intake") or {}).get("dispositions") or {}).items():
                if iid in selected and disposition in ("background", "exclude"):
                    proofs[iid] = {"kind": "model_intake", "disposition": disposition, "step_id": row.id}
    if run.status != "succeeded":
        global_failures.append(f"run {run.status}")
    # Reused unit results remain valid only while their ledger is still done.
    # A subsequent membership change invalidates this row back to pending.
    reusable = list(db.scalars(select(ItemStage).where(ItemStage.namespace == namespace,
        ItemStage.unit_id.in_(known), ItemStage.status == "done")))
    receipt_runs = {r.id: r for r in db.scalars(select(WorkflowRun).where(
        WorkflowRun.id.in_({r.run_id for r in reusable if r.run_id})))}
    reusable = [r for r in reusable if r.run_id == run_id or (
        (prior := receipt_runs.get(r.run_id)) is not None and prior.status == "succeeded"
        and prior.ended_at is not None and run.started_at is not None and prior.ended_at <= run.started_at)]
    done = {(r.unit_id, r.step) for r in reusable if r.step in successful}
    triage_runs = {r.unit_id: r.run_id for r in reusable if r.step == "triage"}
    for row in stages:
        if row.status in ("failed", "abstained", "pending", "running"):
            fail(row.unit_id, f"unit {row.step}: {row.status}")
    snapshots = {}
    for iid in selected:
        source = db.get(SourceItem, iid)
        snapshot = as_of(db, source, clock) if source else None
        if snapshot is None or not clock.visible(snapshot):
            fail(iid, "no clock-eligible immutable source snapshot")
        else:
            snapshots[iid] = {"text_digest": sha256(snapshot.text or ""),
                "source_revision": ((snapshot.meta or {}).get("retrospective") or {}).get("source_revision"),
                "published_at": snapshot.published_at.isoformat() if snapshot.published_at else None}
        if iid not in proofs and not any(unit == iid and "cluster" in step for unit, step in done):
            fail(iid, "no completed clustering receipt")
    for sid, story in stories.items():
        triage = story.triage or {}
        if story.last_seen_at > clock.as_of:
            fail(sid, "story metadata beyond report clock")
        for step, reason in (triage.get("pending_stages") or {}).items():
            fail(sid, f"story {step}: {reason}")
        call = triage.get("call") or {}
        if (triage.get("semantic_action") in ("retain", "exclude") and call.get("call_id")
                and call.get("run_id") == triage_runs.get(sid)
                and parse_dt(call.get("as_of")) is not None and parse_dt(call["as_of"]) <= clock.as_of
                and any(unit == sid and step == "triage" for unit, step in done)):
            proofs[sid] = {"kind": "model_triage", "disposition": triage["semantic_action"], "call_id": call["call_id"]}
    extractions = {r.story_id: r for r in db.scalars(select(Extraction).where(Extraction.run_id == run_id,
                                                                                         Extraction.status == "ok"))}
    for row in db.scalars(select(SuppressionLog).where(SuppressionLog.run_id == run_id)):
        if row.unit_id not in stories or row.step not in successful:
            continue
        if row.rule == "llm:claim_withheld" and ((row.detail or {}).get("decision") or {}).get("call"):
            proofs[row.unit_id] = {"kind": "model_withheld", "receipt_id": row.id}
        if row.rule == "llm:reader_irrelevant":
            ext = extractions.get(row.unit_id)
            if ext and ((ext.output or {}).get("relevant") is False or (ext.output or {}).get("type") == "other"):
                proofs[row.unit_id] = {"kind": "model_reader_irrelevant", "receipt_id": row.id, "extraction_id": ext.id}
    from services.workspaces.runtime import resolved_settings
    expected = {a["id"] for a in resolved_settings(db).get("audiences") or []}
    delivery_rows = list(db.scalars(select(SuppressionLog).where(SuppressionLog.run_id == run_id,
        SuppressionLog.unit_kind == "alert", SuppressionLog.rule == "delivery:retrospective")))
    routed = {}
    for ins in insights:
        from services.insights.recovery import reuse_for
        reused = reuse_for(db, ins, run_id, clock, namespace) if ins.run_id != run_id and "revise" in successful else None
        if ins.run_id != run_id and reused is None:
            continue
        selections = (ins.features or {}).get("audience_selection") or {}
        if (ins.status not in ("verified", "caveated", "published")
                or (ins.field_status or {}).get("claim") not in ("publishable", "caveated")
                or not (ins.features or {}).get("support_review", {}).get("call", {}).get("call_id")
                or "route" not in successful
                or not expected or not expected.issubset(selections) or not payload_matches(db, ins)):
            fail(ins.story_id, f"finding {ins.id} lacks a terminal publication/routing proof")
            continue
        delivery = {}
        valid = True
        for audience in expected:
            selection = selections[audience]
            call = selection.get("call") or {}
            if (call.get("run_id") != run_id or not call.get("call_id")
                    or (reused is not None and selection.get("recovery_receipt_id") != reused.id)):
                valid = False
                break
            if selection.get("decision") in ("digest", "retain", "investigate"):
                continue
            receipt = next((row for row in delivery_rows if row.unit_id == ins.id and row.audience == audience
                and row.step in successful and retrospective_delivery_matches(row.detail or {}, clock=clock,
                    namespace=namespace, revision=ins.revision, payload_digest=sha256(insight_payload(ins)),
                    selection_digest=sha256(selection))), None)
            if selection.get("decision") == "alert" and receipt is not None:
                delivery[audience] = {"status": "suppressed_retrospective", "receipt_id": receipt.id}
            else:
                valid = False
                break
        if valid:
            routed.setdefault(ins.story_id, []).append({"insight_id": ins.id,
                "revision": ins.revision, "audiences": sorted(expected), "delivery": delivery,
                **({"recovery_receipt_id": reused.id, "origin_run_id": ins.run_id} if reused else {})})
        else:
            fail(ins.story_id, f"finding {ins.id} has incomplete routing or undelivered alert")
    for sid, receipts in routed.items():
        proofs[sid] = {"kind": "gated_model_routing", "findings": receipts}
    result = classify(selected, memberships, proofs, pending, global_failures)
    result.update(run_id=run_id, namespace=namespace, clock=clock.to_dict(),
                  synthesis_pending=synthesis_pending)
    result["proofs"] = {iid: {**proof, "source": snapshots.get(iid),
        "story_ids": memberships.get(iid, [])} for iid, proof in result["proofs"].items()}
    return result
