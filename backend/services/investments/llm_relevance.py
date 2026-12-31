"""Model-owned fund relevance. GET reads retained decisions; only explicit generation calls a model.

Portfolio membership and source access are facts checked by code. Meaning, priority,
direction, and next actions come exclusively from the structured model response.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from db.base import SessionLocal
from db.investment_relevance_models import FundFindingImpact
from db.kg_models import Node
from db.types import new_id, now, sha256
from services.config.store import ConfigNotFound, ConfigView
from services.evidence.snapshots import for_evidence
from services.investments import access, conditions, economic, reviews
from services.llm import gateway, prompts
from services.llm.types import Abstain
from services.portfolio import imports
from services.verify.quotes import normalise
from services.workspaces.runtime import resolve

VERSION = "llm-fund-relevance/v2"


class Exposure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument_id: str
    direction: Literal["positive", "negative", "neutral", "mixed", "unknown"]
    fund_direction: Literal["positive", "negative", "neutral", "mixed", "unknown"]
    mechanism: str = Field(min_length=10, max_length=2000)
    evidence_status: Literal["supported", "inferred", "uncertain"]
    evidence_ids: list[str] = Field(min_length=1, max_length=12)
    horizon: str = Field(min_length=1, max_length=200)
    next_action: str = Field(min_length=5, max_length=1000)
    falsifier: str = Field(min_length=5, max_length=1000)
    caveats: list[str] = Field(default_factory=list, max_length=8)


class FundImplication(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["assessed", "needs_research"]
    priority: Literal["critical", "high", "medium", "low", "unknown"]
    direction: Literal["positive", "negative", "neutral", "mixed", "unknown"]
    novelty: Literal["new", "repeated", "unknown"]
    reason: str = Field(min_length=10, max_length=2500)
    next_action: str = Field(min_length=5, max_length=1500)
    evidence_ids: list[str] = Field(min_length=1, max_length=12)
    exposures: list[Exposure] = Field(default_factory=list, max_length=12)
    limitations: list[str] = Field(default_factory=list, max_length=12)


class FundReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["accept", "revise"]
    reason: str = Field(min_length=10, max_length=3000)
    issues: list[str] = Field(default_factory=list, max_length=12)


def review_configuration(view, config):
    profile = config.get("fund_review_profile", "judge_a")
    prompt = replace(prompts.parse(view.body("prompt", config.get("fund_review_prompt", "fund_review"))), role=profile)
    settings = gateway.resolve_for(profile, view=view, block_llm={"profile": profile}, tier="judge").as_dict()
    return prompt, profile, settings


def configuration(db):
    pack = resolve(db).default_pack
    view = ConfigView(db, pack)
    body = view.body("pack", pack)
    config = body.get("research_decisions") or {}
    return pack, view, config


def enabled(db):
    try:
        return configuration(db)[2].get("mode") == "llm"
    except (ConfigNotFound, KeyError):
        return False


def inputs(db, finding_id, ctx):
    item = economic.finding(db, finding_id, ctx["cutoff"], shared=ctx["shared"])
    evidence = []
    ids = set(item.evidence_ids or [])
    for relationship in ctx["relationships"]:
        if relationship.subject_id in item.entities:
            ids.update(relationship.evidence_ids or [])
    # Expand lineage to source spans. A prior graph exposure or model output is
    # not independent evidence for the next model's economic interpretation.
    queue, seen = sorted(ids), set()
    while queue and len(seen) < 150:
        identifier = queue.pop(0)
        if identifier in seen:
            continue
        seen.add(identifier)
        if conditions.source(db, identifier, ctx["cutoff"], 36500, shared=ctx["shared"]):
            row = access.evidence(db, identifier, shared=ctx["shared"])
            if not row.source_item_id:
                queue.extend(row.inputs or [])
                continue
            captured = for_evidence(db, row, as_of=ctx["cutoff"])
            text = normalise(captured.text or "") if captured else ""
            quote = normalise(row.value) if isinstance(row.value, str) else ""
            offset = text.find(quote) if quote else -1
            # Bounded immutable source surroundings retain table headers/units.
            # This is context assembly, never a judgment about financial meaning.
            surrounding = text[max(0, offset - 1000):offset + len(quote) + 400] if offset >= 0 else None
            evidence.append({"id": row.id, "value": row.value, "url": row.url,
                "source_context": surrounding,
                "published_at": row.published_at, "available_at": row.available_at})
    candidates = {key: {"id": key, "name": row.name, "ticker": row.ticker, "weight": str(row.weight),
        "asset_class": row.asset_class,
        "holding_status": "held" if row.weight else "not_held"} for key, row in ctx["positions"].items()}
    relationships = []
    for relation in ctx["relationships"]:
        if relation.subject_id not in item.entities:
            continue
        if not set(relation.evidence_ids or []) <= {row["id"] for row in evidence}:
            continue
        relationships.append({"id": relation.id, "subject": relation.subject_id, "instrument": relation.instrument_id,
            "definition": relation.definition, "evidence_ids": relation.evidence_ids})
        if relation.instrument_id not in candidates:
            node = db.get(Node, relation.instrument_id)
            if node:
                candidates[node.id] = {"id": node.id, "name": node.name, "ticker": (node.attrs or {}).get("ticker"),
                    "asset_class": (node.attrs or {}).get("asset_class", "unknown"),
                    "weight": None, "holding_status": "unknown"}
    # Explicit exposure-map identities are context, not automatic relevance judgments.
    for path in item.exposure_paths or []:
        identifier = path.get("instrument_id") or ("instrument:" + path["ticker"].upper() if path.get("ticker") else None)
        node = db.get(Node, identifier) if identifier else None
        if node and node.kind == "instrument" and node.id not in candidates:
            candidates[node.id] = {"id": node.id, "name": node.name, "ticker": (node.attrs or {}).get("ticker"),
                "asset_class": (node.attrs or {}).get("asset_class", "unknown"),
                "weight": None, "holding_status": "unknown"}
    if len(candidates) > 250:
        raise HTTPException(422, "Fund context exceeds 250 instruments; narrow the declared research scope")
    snapshot = ctx["snapshot"]
    payload = reviews.json_value({"fund": {"id": ctx["fund"].id, "name": ctx["fund"].name},
        "snapshot": {"id": snapshot.id, "effective_at": snapshot.effective_at, "recorded_at": snapshot.recorded_at,
            "source": snapshot.source_name, "provenance": imports.provenance(db, snapshot)} if snapshot else None,
        "coverage": ctx["coverage"], "finding": {"id": item.id, "claim": item.claim, "revision": item.revision,
            "entities": item.entities, "available_at": item.available_at},
        "candidate_instruments": sorted(candidates.values(), key=lambda value: value["id"]),
        "weight_basis": "fraction_of_total_fund_NAV_not_normalized_to_disclosed_subset",
        "economic_relationships": sorted(relationships, key=lambda value: value["id"]),
        "evidence": sorted(evidence, key=lambda value: value["id"])})
    pack, view, config = configuration(db)
    prompt = prompts.parse(view.body("prompt", config.get("fund_prompt", "fund_implication")))
    profile = config.get("fund_profile", "orchestrator")
    prompt = replace(prompt, role=profile)
    model_settings = gateway.resolve_for(profile, view=view, block_llm={"profile": profile}, tier="reader")
    review_prompt, _, review_settings = review_configuration(view, config)
    digest = sha256({"version": VERSION, "payload": payload, "prompt": prompt.__dict__,
        "schema": FundImplication.model_json_schema(), "model": model_settings.as_dict(),
        "review_prompt": review_prompt.__dict__, "review_model": review_settings,
        "review_schema": FundReview.model_json_schema()})
    return payload, digest, prompt, view, profile


def pending(ctx, item, reason, digest=None):
    return reviews.json_value({"fund_id": ctx["fund"].id, "fund_name": ctx["fund"].name, "finding_id": item["id"],
        "finding": item, "snapshot_id": ctx["snapshot"].id if ctx["snapshot"] else None,
        "snapshot_effective_at": ctx["snapshot"].effective_at if ctx["snapshot"] else None,
        "knowledge_cutoff": ctx["cutoff"], "visibility": "workspace" if ctx["shared"] else "private",
        "status": "unknown", "assessment_status": "pending", "review_priority": "unknown", "direction": "unknown",
        "reason": reason, "novelty": "unknown", "exposures": [], "affected_assumptions": [], "rule_contributions": [],
        "policy": {"mode": "llm"}, "rule_version": VERSION, "coverage": ctx["coverage"],
        "sample_inputs": bool(ctx["snapshot"] and ctx["snapshot"].sample), "evidence_ids": [],
        "limitations": ["Research priority and implications await an evidence-backed model assessment. No rules-based fallback is used."],
        "private_sources_unavailable": False, "input_hash": digest or sha256([VERSION, ctx["fund"].id, item["id"], reason])})


def retained(db, finding_id, ctx):
    payload, digest, _, _, _ = inputs(db, finding_id, ctx)
    query = select(FundFindingImpact).where(FundFindingImpact.fund_id == ctx["fund"].id,
        FundFindingImpact.finding_id == finding_id, FundFindingImpact.input_hash == digest,
        FundFindingImpact.recorded_at <= ctx["cutoff"], FundFindingImpact.result["rule_version"].astext == VERSION)
    if ctx["shared"]:
        query = query.where(FundFindingImpact.visibility == "workspace")
    row = db.scalar(query.order_by(FundFindingImpact.recorded_at.desc()).limit(1))
    if row:
        return {**row.result, "impact_id": row.id}
    return pending(ctx, payload["finding"], "No retained model assessment for these exact evidence, holdings, and configuration inputs.", digest)


async def generate(fund_id, finding_id, principal, *, snapshot_id=None, shared=True):
    from services.investments import fund_relevance
    cutoff = now()
    with SessionLocal() as db:
        access.writer(db, principal, role="operator" if shared else "analyst")
        if not enabled(db):
            raise HTTPException(409, "Enable the pack's LLM research decisions before generating fund implications")
        ctx = fund_relevance.context(db, fund_id, cutoff, snapshot_id=snapshot_id, shared=shared)
        payload, digest, prompt, view, profile = inputs(db, finding_id, ctx)
        old = retained(db, finding_id, ctx)
        if old.get("assessment_status") != "pending":
            return old
        if ctx["snapshot"] is None or not payload["evidence"]:
            return pending(ctx, payload["finding"], "An accepted holdings snapshot and eligible source evidence are required.", digest)
        base = pending(ctx, payload["finding"], "Model assessment pending.", digest)
        settings = gateway.resolve_for(profile, view=view, block_llm={"profile": profile}, tier="reader").as_dict()
        _, _, config = configuration(db)
        review_prompt, review_profile, review_settings = review_configuration(view, config)
    # No database transaction stays open across network/model execution.
    result = await gateway.call(profile, prompt, {"context": payload}, schema=FundImplication,
        overrides=settings, ref={"workflow": "portfolio.research", "step": "fund_implication", "unit": finding_id})
    if isinstance(result, Abstain):
        return {**base, "reason": "Model assessment pending: " + result.reason}
    allowed_evidence = {entry["id"] for entry in payload["evidence"]}
    candidates = {entry["id"]: entry for entry in payload["candidate_instruments"]}
    calls = []
    review_calls = []
    for attempt in range(2):  # One bounded model repair, with the same full review afterward.
        calls.append({"call_id": result.call_id, "model": result.model, "cost_usd": result.cost_usd})
        answer = result.parsed
        if not set(answer.evidence_ids) <= allowed_evidence or any(exposure.instrument_id not in candidates
                or not set(exposure.evidence_ids) <= allowed_evidence for exposure in answer.exposures):
            return {**base, "reason": "Model assessment pending: output refers to an instrument or evidence outside its supplied context."}
        review = await gateway.call(review_profile, review_prompt,
            {"context": payload, "assessment": answer.model_dump(mode="json")}, schema=FundReview,
            overrides=review_settings, ref={"workflow": "portfolio.research", "step": "fund_review", "unit": finding_id})
        if isinstance(review, Abstain):
            return {**base, "reason": "Model review pending: " + review.reason}
        review_calls.append({"call_id": review.call_id, "model": review.model, "cost_usd": review.cost_usd,
            "prompt_ref": review_prompt.ref, **review.parsed.model_dump()})
        if review.parsed.verdict == "accept":
            break
        if attempt:
            return {**base, "reason": "Model review requires more research: " + review.parsed.reason,
                "review": review_calls[-1], "writer_calls": calls}
        result = await gateway.call(profile, prompt,
            {"context": {**payload, "review_feedback": review.parsed.model_dump(),
                "rejected_assessment": answer.model_dump(mode="json")}}, schema=FundImplication,
            overrides=settings, ref={"workflow": "portfolio.research", "step": "fund_repair", "unit": finding_id})
        if isinstance(result, Abstain):
            return {**base, "reason": "Model repair pending: " + result.reason, "review": review_calls[-1]}
    exposures = []
    for exposure in answer.exposures:
        fact = candidates[exposure.instrument_id]
        exposures.append({"instrument_id": exposure.instrument_id, "instrument_name": fact["name"], "ticker": fact["ticker"],
            "holding_status": fact["holding_status"], "weight": fact["weight"], "direction": exposure.direction,
            "fund_direction": exposure.fund_direction, "review_priority": answer.priority, "assessment_ids": [],
            "mechanisms": [{"mechanism": exposure.mechanism, "evidence_status": exposure.evidence_status,
                "evidence_ids": exposure.evidence_ids, "source_eligible": True}], "reasons": [exposure.mechanism],
            "horizon": exposure.horizon, "next_action": exposure.next_action, "falsifier": exposure.falsifier,
            "caveats": exposure.caveats})
    output = {**base, "assessment_status": answer.status, "review_priority": answer.priority, "direction": answer.direction,
        "reason": answer.reason, "next_action": answer.next_action, "novelty": answer.novelty, "exposures": exposures,
        "status": "known_exposure" if any(e["holding_status"] == "held" for e in exposures) else "unknown",
        "evidence_ids": sorted(set(answer.evidence_ids) | {eid for e in answer.exposures for eid in e.evidence_ids}),
        "limitations": [*answer.limitations, "Potential implications for dated disclosed positions, not a current book or return forecast."],
        "call": {"call_id": result.call_id, "model": result.model, "prompt_ref": prompt.ref, "cost_usd": result.cost_usd},
        "holdings_provenance": payload["snapshot"]["provenance"],
        "review": review_calls[-1], "review_calls": review_calls, "writer_calls": calls,
        "total_cost_usd": sum(row["cost_usd"] for row in [*calls, *review_calls])}
    output["sources"] = [entry for entry in payload["evidence"] if entry["id"] in output["evidence_ids"]]
    with SessionLocal() as db:
        access.writer(db, principal, role="operator" if shared else "analyst")
        fresh = fund_relevance.context(db, fund_id, now(), snapshot_id=snapshot_id, shared=shared)
        _, current_digest, _, _, _ = inputs(db, finding_id, fresh)
        if current_digest != digest:
            return {**base, "reason": "Inputs changed during analysis; regenerate against the current retained evidence."}
        key = "llm-fund:" + sha256([digest, shared])[:48]
        existing = db.scalar(select(FundFindingImpact).where(FundFindingImpact.owner_id == principal.user_id,
            FundFindingImpact.idempotency_key == key))
        if existing:
            return {**existing.result, "impact_id": existing.id}
        row = FundFindingImpact(id=new_id("ffi"), fund_id=fund_id, finding_id=finding_id,
            snapshot_id=payload["snapshot"]["id"], policy_id=None, knowledge_cutoff=cutoff, recorded_at=now(),
            result=output, input_hash=digest, idempotency_key=key, request_hash=digest,
            owner_id=principal.user_id, visibility="workspace" if shared else "private")
        db.add(row)
        db.commit()
        return {**output, "impact_id": row.id}
