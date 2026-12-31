"""Model-owned research decisions. Code retrieves context and validates references, never invents a semantic fallback.

Opt-in per pack through research_decisions.mode=llm. Decisions retain their prompt/model/call and evidence inputs.
Operational limits are not relevance decisions: unfinished units remain retryable with an explicit pending reason.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator
from sqlalchemy import select, text

from db.insight_models import Insight, Story, StoryItem, WhyFlagged
from db.platform_models import SourceItem
from db.types import new_id, sha256
from services.insights import stories, suppress
from services.llm.types import Abstain

VERSION = "llm-research/v1"
DEFAULTS = {"mode": "llm", "cluster_candidate_limit": 8, "cluster_scan_limit": 500,
            "cluster_batch_size": 1, "cluster_batch_prompt": "semantic_cluster_batch",
            "cluster_batch_profile": "cluster_batch", "cluster_batch_context_chars": 48000, "routing_concurrency": 1,
            "cluster_window_days": 30, "cluster_max_items": 150, "triage_batch": 8,
            "context_chars": 6000, "ranking_batch": 20, "ranking_max_candidates": 200,
            "cluster_prompt": "semantic_cluster", "triage_prompt": "semantic_triage",
            "assessment_prompt": "semantic_assess", "ranking_prompt": "semantic_rank",
            "judge_prompt": "semantic_support"}


def settings(ctx) -> dict:
    body = ctx.view.body("pack", ctx.view.pack) if ctx.view.has("pack", ctx.view.pack) else {}
    overrides = ctx.params.get("research_decisions") or {}
    return {**DEFAULTS, **(body.get("research_decisions") or {}), **overrides}


def enabled(ctx) -> bool:
    body = ctx.view.body("pack", ctx.view.pack) if ctx.view.has("pack", ctx.view.pack) else {}
    return (body.get("research_decisions") or {}).get("mode") == "llm"


def receipt(ctx, result, prompt: str, inputs: dict) -> dict:
    return {"version": VERSION, "call_id": result.call_id, "model": result.model,
            "prompt_ref": ctx.prompt(prompt).ref, "input_digest": sha256(inputs),
            "as_of": ctx.clock.as_of.isoformat(), "run_id": ctx.run_id}


def pending(ctx, unit: str, reason: str, *, kind="story", claimed=False):
    ctx.notes.setdefault("pending", []).append({"unit": unit, "reason": reason[:300]})
    if not claimed:
        with ctx.session() as db:
            story = db.get(Story, unit)
            if story is None:
                insight = db.get(Insight, unit)
                story = db.get(Story, insight.story_id) if insight else None
            if story is not None:
                story.triage = {**(story.triage or {}), "pending_stages": {
                    **((story.triage or {}).get("pending_stages") or {}), ctx.step_id: reason[:300]}}
    if claimed:
        # failed is retryable in the ledger; abstained is terminal and would silently lose work.
        ctx.finish(unit, "failed", unit_kind=kind, drop_reason=f"pending:{reason}"[:400])


def resolved(ctx, story_id: str):
    with ctx.session() as db:
        story = db.get(Story, story_id)
        if story is not None:
            stages = dict((story.triage or {}).get("pending_stages") or {})
            stages.pop(ctx.step_id, None)
            story.triage = {**(story.triage or {}), "pending_stages": stages}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventAssignment(Strict):
    relation: Literal["duplicate", "additional_evidence", "update", "correction", "related_distinct", "new", "uncertain"]
    story_id: str | None = None
    title: str = Field(max_length=240)
    reason: str = Field(max_length=700)
    entity_ids: list[str] = Field(default_factory=list, max_length=20)


class Annotation(Strict):
    id: str
    action: Literal["extract", "investigate", "aggregate", "retain", "exclude", "uncertain"]
    label: Literal["irrelevant", "routine", "notable", "material"]
    event_type: str = Field(max_length=80)
    concrete_change: str = Field(max_length=700)
    entities: list[str] = Field(default_factory=list, max_length=20)
    themes: list[str] = Field(default_factory=list, max_length=12)
    investment_relevance: str = Field(max_length=500)
    ai_team_relevance: str = Field(max_length=500)
    missing_context: list[str] = Field(default_factory=list, max_length=8)
    reason: str = Field(max_length=700)


class Annotations(Strict):
    items: list[Annotation] = Field(max_length=30)


class AudienceDecision(Strict):
    audience: str
    priority: Literal["critical", "high", "medium", "low"]
    score: int = Field(ge=0, le=100)
    decision: Literal["alert", "digest", "investigate", "retain"]
    reason: str = Field(max_length=700)
    next_action: str = Field(max_length=700)
    urgent: bool = False


class Assessment(Strict):
    tier: Literal["critical", "high", "medium", "low"]
    score: int = Field(ge=0, le=100)
    reason: str = Field(max_length=700)
    evidence_support: Literal["supported", "qualified", "unsupported", "uncertain"]
    novelty: Literal["new", "update", "repeated", "unknown"]
    material_change: bool
    investigation_required: bool
    audiences: list[AudienceDecision] = Field(max_length=12)


class Support(Strict):
    verdict: Literal["supported", "qualified", "unsupported", "uncertain"]
    reason: str = Field(max_length=3000)
    limitations: list[str] = Field(default_factory=list, max_length=8)


class ClaimRepair(Strict):
    # Repairs may need explicit source qualifications beyond the initial headline budget.
    claim: str = Field(max_length=800)
    investment_take: str = Field(max_length=700)
    ai_team_take: str = Field(max_length=700)
    limitations: list[str] = Field(default_factory=list, max_length=8)


class RankedFinding(Strict):
    id: str
    score: int = Field(ge=0, le=100)
    decision: Literal["alert", "digest", "investigate", "retain"]
    reason: str = Field(max_length=2000)


class Ranking(Strict):
    items: list[RankedFinding] = Field(max_length=100)


def exact_id_schema(base, entry, *, field, id_field, identifiers):
    """Make structural completeness visible to the gateway's existing bounded model repair."""
    expected = tuple(identifiers)
    maximum = base.model_json_schema()["properties"][field].get("maxItems")
    if not expected or len(set(expected)) != len(expected) or (maximum and len(expected) > maximum):
        raise ValueError("expected IDs must be nonempty, unique, and within the original schema bound")
    bound_entry = create_model(entry.__name__ + "Bound", __base__=entry,
        **{id_field: (Literal[expected], ...)})

    @model_validator(mode="after")
    def exact_ids(self):
        observed = [getattr(value, id_field) for value in getattr(self, field)]
        if len(observed) != len(expected) or set(observed) != set(expected):
            raise ValueError(f"Return each expected {id_field} exactly once: {list(expected)}")
        return self

    return create_model(base.__name__ + "Bound", __base__=base,
        __validators__={"exact_ids": exact_ids},
        **{field: (list[bound_entry], Field(min_length=len(expected), max_length=len(expected)))})


def visible_members(ctx, db, story_id):
    from services.evidence.snapshots import as_of
    return [visible for item in stories.members(db, story_id) if (visible := as_of(db, item, ctx.clock)) is not None]


def source_chronology(ctx, db, story_id):
    """Only immutable source versions visible to this run; never later mutable metadata."""
    from dataclasses import replace

    from services.evidence.snapshots import as_of

    clock = ctx.clock if ctx.clock.is_replay else replace(ctx.clock, mode="replay")
    rows = []
    members = stories.members(db, story_id)
    story = db.get(Story, story_id)
    synthetic_ids = ((story.triage or {}).get("synthesis_source_ids") or []) if story else []
    known = {item.item_id for item in members}
    members = [*members, *[item for identifier in synthetic_ids[:24] if identifier not in known
                           and (item := db.get(SourceItem, identifier)) is not None]]
    for item in members[:4]:
        source = as_of(db, item, clock)
        if source is None:
            rows.append({"id": item.item_id, "chronology_status": "immutable version unavailable"})
            continue
        meta = source.meta or {}
        row = {"id": source.item_id, "url": source.url}
        for name in ("published_at", "available_at", "first_seen_at", "fetched_at"):
            value = getattr(source, name, None)
            row[name] = value.isoformat() if value else None
        row["stored_context"] = {key: str(meta[key])[:1200] for key in (
            "older_source_year", "coverage_limitation", "publication_date_status", "date_basis",
            "retrospective") if key in meta}
        rows.append(row)
    return rows


def existing_memberships(ctx, item_ids):
    """Reuse only unambiguous memberships whose source and event metadata are clock-eligible."""
    from services.evidence.snapshots import as_of
    assigned, blocked, grouped = {}, set(), {}
    with ctx.session() as db:
        for iid, story in db.execute(select(StoryItem.item_id, Story).join(Story, Story.id == StoryItem.story_id)
                .where(StoryItem.item_id.in_(item_ids or []), Story.namespace == ctx.namespace)):
            grouped.setdefault(iid, []).append(story)
        for iid, matches in grouped.items():
            item = db.get(SourceItem, iid)
            visible = as_of(db, item, ctx.clock) if item is not None else None
            if len(matches) != 1 or visible is None or not ctx.clock.visible(visible):
                reason = "existing membership ambiguous or source unavailable at cutoff"
            elif matches[0].last_seen_at > ctx.clock.as_of:
                reason = "existing event metadata includes later-window sources"
                ctx.notes["candidate_temporal_coverage_limited"] = True
            else:
                assigned[iid] = matches[0].id
                continue
            blocked.add(iid)
            ctx.notes.setdefault("pending", []).append({"unit": iid, "reason": reason})
    return assigned, blocked


async def cluster(ctx, item_ids: list[str]) -> list[str]:
    cfg = settings(ctx)
    if int(cfg.get("cluster_batch_size", 1)) > 1:
        from services.insights.cluster_batch import cluster as batched_cluster
        return await batched_cluster(ctx, item_ids)
    prompt = cfg["cluster_prompt"]
    ctx.notes["candidate_temporal_boundary"] = "Event metadata newer than the run cutoff is excluded; candidate coverage can be incomplete."
    limit = max(1, min(int(cfg["cluster_max_items"]), 1000))
    # Existing membership is a stored model decision, not a new URL/similarity judgment.
    existing, blocked_memberships = existing_memberships(ctx, item_ids)
    from db.workflow_models import StepRun
    with ctx.session() as db:
        attribution_map = {}
        for step_row in db.scalars(select(StepRun).where(StepRun.run_id == ctx.run_id, StepRun.status == "succeeded")):
            attribution_map.update((step_row.detail or {}).get("semantic_attribution") or {})
    assigned = dict(existing)
    output = list(dict.fromkeys(assigned.values()))
    todo = [iid for iid in dict.fromkeys(item_ids or []) if iid not in assigned and iid not in blocked_memberships]
    with ctx.session() as db:
        chronological = list(db.scalars(select(SourceItem.item_id).where(SourceItem.item_id.in_(todo))
            .order_by(SourceItem.available_at.asc(), SourceItem.first_seen_at.asc(), SourceItem.item_id)))
    for missing in sorted(set(todo) - set(chronological)):
        pending(ctx, missing, "requested source unavailable", kind="item")
    todo = chronological
    ctx.notes["deferred_by_capacity"] = max(0, len(todo) - limit)
    for iid in ctx.claim(todo[:limit], unit_kind="item"):
        with ctx.session() as db:
            item = db.get(SourceItem, iid)
            if item is None:
                pending(ctx, iid, "source unavailable", kind="item", claimed=True)
                continue
            from services.evidence.snapshots import as_of
            item = as_of(db, item, ctx.clock)
            if item is None:
                pending(ctx, iid, "source not visible at cutoff", kind="item", claimed=True)
                continue
            at = item.available_at or item.first_seen_at
            candidates = list(db.scalars(select(Story).where(Story.namespace == ctx.namespace,
                Story.last_seen_at >= at - timedelta(days=int(cfg["cluster_window_days"])), Story.first_seen_at <= at,
                Story.last_seen_at <= ctx.clock.as_of)
                .order_by(Story.last_seen_at.desc(), Story.id).limit(int(cfg["cluster_scan_limit"]) + 1)))
            ctx.notes["candidate_scan_truncated"] = ctx.notes.get("candidate_scan_truncated", False) or len(candidates) > int(cfg["cluster_scan_limit"])
            candidates = candidates[:int(cfg["cluster_scan_limit"])]
            from services.features import embeddings
            texts = [f"{item.title or ''}\n{(item.text or '')[:int(cfg['context_chars'])]}"]
            texts += [s.title for s in candidates]
            cohort = embeddings.embed_batch(texts)
            ranked = sorted(zip(candidates, cohort.vectors[1:]), key=lambda pair:
                -embeddings.cosine(cohort.vectors[0], pair[1]))[:int(cfg["cluster_candidate_limit"])]
            packs = []
            for story, _ in ranked:
                members = visible_members(ctx, db, story.id)[:3]
                packs.append({"id": story.id, "title": story.title, "entities": story.entities,
                              "sources": [{"id": m.item_id, "url": m.url, "text": (m.text or "")[:2000]} for m in members]})
            # Entity references are suggested retrieval context; model chooses attribution.
            from db.kg_models import Node
            attribution = attribution_map.get(iid) or {}
            if attribution and (attribution.get("content_hash") != item.content_hash or attribution.get("text_digest") != sha256(item.text or "")):
                pending(ctx, iid, "attribution snapshot differs", kind="item", claimed=True)
                continue
            attributed_entities = attribution.get("entities", item.entities or [])
            entity_ids = set(attributed_entities) | {e for s, _ in ranked for e in s.entities or []}
            entities = [{"id": n.id, "name": n.name, "kind": n.kind} for n in db.scalars(select(Node).where(Node.id.in_(entity_ids)))]
            inputs = {"publication": {"id": iid, "title": item.title, "url": item.url, "text": texts[0],
                       "date": str(at), "candidate_entities": entities}, "candidates": packs,
                      "as_of": ctx.clock.as_of.isoformat()}
            item_url = item.canonical_url or item.url
        try:
            result = await ctx.llm(inputs, schema=EventAssignment, prompt=prompt, profile=cfg.get("cluster_profile", "triage"), unit=iid)
        except Exception as exc:
            pending(ctx, iid, f"model unavailable:{type(exc).__name__}", kind="item", claimed=True)
            continue
        if isinstance(result, Abstain):
            pending(ctx, iid, result.reason, kind="item", claimed=True)
            continue
        decision = result.parsed
        candidate_ids = {p["id"] for p in packs}
        join = decision.relation in ("duplicate", "additional_evidence", "update", "correction")
        if decision.relation == "uncertain" or (join and decision.story_id not in candidate_ids) or (not join and decision.story_id is not None):
            pending(ctx, iid, "unresolved or invalid event reference", kind="item", claimed=True)
            continue
        if set(decision.entity_ids) - {e["id"] for e in entities}:
            pending(ctx, iid, "unresolved entity reference", kind="item", claimed=True)
            continue
        with ctx.session() as db:
            # Serialize membership writes; network/model calls happen outside the transaction.
            from sqlalchemy import text
            db.execute(text("select pg_advisory_xact_lock(:key)"), {"key": int(sha256(ctx.namespace + ':semantic-cluster')[:15], 16)})
            current_source = db.get(SourceItem, iid)
            visible_source = as_of(db, current_source, ctx.clock) if current_source is not None else None
            if (visible_source is None or not ctx.clock.visible(visible_source)
                    or visible_source.content_hash != item.content_hash
                    or sha256(visible_source.text or "") != sha256(item.text or "")):
                ctx.notes.setdefault("pending", []).append({"unit": iid, "reason": "source changed since model input"})
                ctx.finish(iid, "failed", unit_kind="item", drop_reason="pending:source changed", db=db)
                continue
            previous = stories._story_of(db, iid, ctx.namespace)
            if previous:
                previous_story = db.get(Story, previous)
                if previous_story is None or previous_story.last_seen_at > ctx.clock.as_of:
                    ctx.notes.setdefault("pending", []).append({"unit": iid, "reason": "concurrent event metadata newer than cutoff"})
                    ctx.finish(iid, "failed", unit_kind="item", drop_reason="pending:future event metadata", db=db)
                else:
                    output.append(previous)
                    ctx.finish(iid, "done", unit_kind="item", db=db)
                continue
            story = db.get(Story, decision.story_id) if join else None
            if join and (story is None or story.namespace != ctx.namespace or story.last_seen_at > ctx.clock.as_of):
                ctx.finish(iid, "failed", unit_kind="item", drop_reason="pending:target unavailable", db=db)
                continue
            trace = {**decision.model_dump(), "call": receipt(ctx, result, prompt, inputs)}
            if story is None:
                story = Story(id=new_id("sto"), namespace=ctx.namespace, pack=ctx.view.pack, run_id=ctx.run_id,
                    title=decision.title, canonical_url=item_url, entities=decision.entity_ids,
                    first_seen_at=at, last_seen_at=at, available_at=at, status="open", triage={"event_assignment": trace})
                db.add(story)
                db.flush()
            else:
                from services.workflow.unit_ledger import invalidate
                invalidate(db, unit_kind="story", unit_id=story.id, namespace=ctx.namespace)
                story.last_seen_at = max(story.last_seen_at, at)
                story.first_seen_at = min(story.first_seen_at, at)
                story.available_at = min(story.available_at, at) if story.available_at else at
                story.entities = list(dict.fromkeys([*story.entities, *decision.entity_ids]))
                story.status = "open"
                story.triage = {**(story.triage or {}), "event_assignment": trace}
            db.add(StoryItem(story_id=story.id, item_id=iid, joined_by="llm", similarity=None))
            db.flush()
            immutable_members = visible_members(ctx, db, story.id)
            story.source_count = len(immutable_members)
            story.embedding_context = {"mode": "model_decided_event", "member_ids": [m.item_id for m in immutable_members]}
            story.centroid = None
            # Legacy non-null counter is not a model independence assessment.
            story.embedding_context["source_independence"] = "not_assessed"
            source = db.get(SourceItem, iid)
            source.meta = {**(source.meta or {}), "semantic_event": {**trace, "story_id": story.id, "namespace": ctx.namespace}}
            ctx.finish(iid, "done", unit_kind="item", cost_usd=result.cost_usd, output_ref=story.id, db=db)
            output.append(story.id)
    ctx.notes["semantic_stories"] = len(set(output))
    return list(dict.fromkeys(output))


async def triage(ctx, story_ids: list[str]) -> list[str]:
    cfg, kept = settings(ctx), []
    prompt = cfg["triage_prompt"]
    claimed = ctx.claim(story_ids or [], unit_kind="story")
    with ctx.session() as db:
        # Resume downstream work even when the accepted triage result is cached in the unit ledger.
        for s in db.scalars(select(Story).where(Story.id.in_(set(story_ids or []) - set(claimed)))):
            if (s.triage or {}).get("semantic_action") in ("extract", "investigate"):
                kept.append(s.id)
        from services.workspaces.runtime import resolved_settings
        audiences = resolved_settings(db).get("audiences") or []
    batch_size = max(1, min(20, int(cfg["triage_batch"])))
    jobs = []
    for start in range(0, len(claimed), batch_size):
        batch = claimed[start:start + batch_size]
        with ctx.session() as db:
            inputs = {"audiences": audiences, "as_of": ctx.clock.as_of.isoformat(), "items": []}
            for sid in batch:
                story = db.get(Story, sid)
                all_members = visible_members(ctx, db, sid)
                members = all_members[:4]
                inputs["items"].append({"id": sid, "title": story.title, "entities": story.entities,
                    "source_chronology": source_chronology(ctx, db, sid),
                    "all_sources_included": len(all_members) <= 4,
                    "sources": [{"id": m.item_id, "kind": m.kind, "url": m.url,
                                 "text": (m.text or "")[:int(cfg["context_chars"])],
                                 "snapshot_digest": sha256({"hash": m.content_hash, "text": m.text or ""}),
                                 "truncated": len(m.text or "") > int(cfg["context_chars"])} for m in members]})
        jobs.append((batch, inputs))
    async def read_batch(batch, inputs):
        try:
            return await ctx.llm(inputs, schema=Annotations, prompt=prompt,
                profile=cfg.get("triage_profile", "triage"), unit=sha256(batch)[:24])
        except Exception as exc:
            return Abstain(reason=f"model unavailable:{type(exc).__name__}")
    concurrency = max(1, min(int(cfg.get("triage_concurrency", 1)), 32))
    results = []
    for start in range(0, len(jobs), concurrency):
        results.extend(await asyncio.gather(*(read_batch(*job) for job in jobs[start:start + concurrency])))
    for (batch, inputs), result in zip(jobs, results):
        if isinstance(result, Abstain):
            for sid in batch:
                pending(ctx, sid, result.reason, claimed=True)
            continue
        answers = {a.id: a for a in result.parsed.items}
        if len(answers) != len(result.parsed.items) or set(answers) != set(batch):
            for sid in batch:
                pending(ctx, sid, "triage output does not cover the exact input batch", claimed=True)
            continue
        with ctx.session() as db:
            for sid in batch:
                answer = answers[sid]
                story = db.get(Story, sid)
                trace = {**answer.model_dump(), "semantic_action": answer.action,
                         "call": receipt(ctx, result, prompt, inputs)}
                from services.insights.recovery import OPERATIONAL
                original = story.triage or {}
                source_input = next(item for item in inputs["items"] if item["id"] == sid)
                current = visible_members(ctx, db, sid)
                expected_snapshots = {item["id"]: item["snapshot_digest"] for item in source_input["sources"]}
                actual_snapshots = {m.item_id: sha256({"hash": m.content_hash, "text": m.text or ""}) for m in current}
                if (answer.action in ("retain", "exclude") and source_input["all_sources_included"]
                        and expected_snapshots and expected_snapshots == actual_snapshots
                        and story.last_seen_at <= ctx.clock.as_of
                        and (original.get("pending_stages") or {}).get("route") in OPERATIONAL):
                    stages = dict(original["pending_stages"])
                    old_reason = stages.pop("route")
                    audit = suppress.log(db, unit_kind="story", unit_id=sid, step=ctx.step_id,
                        rule="recovery:terminal_triage", reason="Fresh terminal model decision supersedes prior operational routing obligation",
                        run_id=ctx.run_id, detail={"prior_reason": old_reason, "prior_triage": original,
                            "decision": trace, "source_snapshots": actual_snapshots, "clock": ctx.clock.to_dict()})
                    original = {**original, "pending_stages": stages,
                                "recovery_history": [*(original.get("recovery_history") or []), audit.id]}
                story.triage = {**original, **trace}
                if answer.action == "uncertain":
                    story.status = "open"
                    ctx.finish(sid, "failed", drop_reason="pending:model needs context", db=db)
                elif answer.action in ("extract", "investigate"):
                    story.status = "open"
                    kept.append(sid)
                    ctx.finish(sid, "done", cost_usd=result.cost_usd / len(batch), db=db)
                else:
                    story.status = "open" if answer.action == "aggregate" else "suppressed"
                    suppress.log(db, unit_kind="story", unit_id=sid, step=ctx.step_id, rule=f"llm:{answer.action}",
                        reason=answer.reason, detail=trace, run_id=ctx.run_id)
                    ctx.finish(sid, "done", cost_usd=result.cost_usd / len(batch), db=db)
    ctx.notes["kept"] = len(kept)
    return list(dict.fromkeys(kept))


async def _independent_drafts(ctx, drafts, operation, setting):
    """Bound independent readers; each story's review/repair sequence stays ordered."""
    drafts = drafts or []
    concurrency = max(1, min(int(settings(ctx).get(setting, 1)), 32))
    if len({draft.get("story_id") for draft in drafts}) != len(drafts):
        concurrency = 1  # Multiple versions of one story must not race their audit state.
    if concurrency == 1 or len(drafts) <= 1:
        return await operation(ctx, drafts)
    out = []
    for start in range(0, len(drafts), concurrency):
        batches = await asyncio.gather(*(operation(ctx, [draft]) for draft in drafts[start:start + concurrency]))
        out.extend(value for batch in batches for value in batch)
    ctx.notes[setting] = concurrency
    return out


async def assess(ctx, drafts: list[dict]) -> list[dict]:
    out = await _independent_drafts(ctx, drafts, _assess_serial, "assessment_concurrency")
    ctx.notes["assessed"] = len(out)
    return out


async def _assess_serial(ctx, drafts: list[dict]) -> list[dict]:
    cfg, out = settings(ctx), []
    prompt = cfg["assessment_prompt"]
    from services.insights.rate import recent_similar_claims
    from services.workspaces.runtime import resolved_settings
    with ctx.session() as db:
        audiences = resolved_settings(db).get("audiences") or []
    for draft in drafts or []:
        with ctx.session() as db:
            # Same scoped prior-claim reads; avoid measured per-call JIT cost.
            db.execute(text("SET LOCAL jit = off"))
            prior = recent_similar_claims(db, draft.get("claim") or "", ctx.clock.as_of,
                                         namespace=ctx.namespace, story_id=draft.get("story_id"), k=8)
            story = db.get(Story, draft["story_id"])
            inputs = {"finding": {k: draft.get(k) for k in ("claim", "type", "entities", "themes", "citations", "output")},
                      "annotation": story.triage or {}, "prior_claims": prior, "audiences": audiences,
                      "source_chronology": source_chronology(ctx, db, draft["story_id"]),
                      "as_of": ctx.clock.as_of.isoformat()}
        try:
            schema = exact_id_schema(Assessment, AudienceDecision, field="audiences", id_field="audience",
                                     identifiers=sorted(a["id"] for a in audiences))
            result = await ctx.llm(inputs, schema=schema, prompt=prompt, profile=cfg.get("assessment_profile", "triage"), unit=draft["story_id"])
        except Exception as exc:
            pending(ctx, draft["story_id"], f"assessment unavailable:{type(exc).__name__}")
            continue
        if isinstance(result, Abstain):
            pending(ctx, draft["story_id"], result.reason)
            continue
        assessment = result.parsed
        expected = {a["id"] for a in audiences}
        if {a.audience for a in assessment.audiences} != expected or len(assessment.audiences) != len(expected):
            pending(ctx, draft["story_id"], "assessment missing or duplicated audience")
            continue
        if assessment.evidence_support in ("unsupported", "uncertain"):
            pending(ctx, draft["story_id"], "evidence:" + assessment.evidence_support)
            continue
        resolved(ctx, draft["story_id"])
        out.append({**draft, "research_decision": {**assessment.model_dump(), "call": receipt(ctx, result, prompt, inputs)},
                    "ratings": None, "rating_status": "model_assessed"})
    ctx.notes["assessed"] = len(out)
    return out


def apply_assessment(ctx, drafts: list[dict]) -> list[dict]:
    out = []
    for draft in drafts or []:
        decision = draft.get("research_decision")
        if not decision:
            pending(ctx, draft["story_id"], "model assessment unavailable")
            continue
        # Integrity only: these checks cannot assign a priority or semantic meaning.
        if not draft.get("evidence_ids") or not any(c.get("status") == "ok" for c in draft.get("citations") or []):
            pending(ctx, draft["story_id"], "citation integrity unavailable")
            continue
        draft["tier"], draft["tier_rationale"] = decision["tier"], decision["reason"]
        draft["score_version"] = VERSION + ":" + sha256(decision["call"])[0:16]
        draft["features"] = {**draft.get("features", {}), "research_decision": decision,
                             **({"claim_repair": draft["claim_repair"]} if draft.get("claim_repair") else {})}
        draft["order_key"] = [decision["score"], 0, decision["score"]]
        draft["trace"] = {"gates": {"engine": "integrity", "citations": True},
                          "materiality": {"engine": "llm", "rationale": decision["reason"], "decision": decision}}
        out.append(draft)
    return sorted(out, key=lambda d: -d["research_decision"]["score"])


def withhold_claim(ctx, draft: dict, decision: dict):
    """Persist a completed model rejection of this claim; retain its story for later evidence."""
    detail = {"namespace": ctx.namespace, "claim": draft["claim"],
              "citations": draft.get("citations") or [], "decision": decision,
              "claim_repair": draft.get("claim_repair")}
    with ctx.session() as db:
        record = suppress.log(db, unit_kind="claim", unit_id=draft["story_id"], step=ctx.step_id,
            rule="llm:claim_withheld", reason=decision["reason"], detail=detail, run_id=ctx.run_id)
        story = db.get(Story, draft["story_id"])
        if story is not None:
            stages = dict((story.triage or {}).get("pending_stages") or {})
            stages.pop(ctx.step_id, None)
            story.triage = {**(story.triage or {}), "pending_stages": stages,
                "latest_claim_review": {"status": "withheld", "claim_digest": sha256(draft["claim"]),
                    "receipt_id": record.id, "decision": decision}}
        ctx.notes.setdefault("withheld_claims", []).append({"story_id": draft["story_id"],
            "receipt_id": record.id, "reason": decision["reason"]})


async def judge(ctx, drafts: list[dict]) -> list[dict]:
    return await _independent_drafts(ctx, drafts, _judge_serial, "judge_concurrency")


async def _judge_serial(ctx, drafts: list[dict]) -> list[dict]:
    cfg = settings(ctx)
    prompt = cfg["judge_prompt"]
    out = []
    for draft in drafts or []:
        with ctx.session() as db:
            chronology = source_chronology(ctx, db, draft["story_id"])
        inputs = {"source_chronology": chronology, "claim": draft["claim"], "citations": draft.get("citations") or [],
                  "assessment": draft.get("research_decision"), "as_of": ctx.clock.as_of.isoformat()}
        try:
            result = await ctx.llm(inputs, schema=Support, prompt=prompt, profile=cfg.get("judge_profile", "judge_a"), unit=draft["story_id"])
        except Exception as exc:
            pending(ctx, draft["story_id"], f"support review unavailable:{type(exc).__name__}")
            continue
        if isinstance(result, Abstain):
            pending(ctx, draft["story_id"], result.reason)
            continue
        support = result.parsed
        if support.verdict in ("unsupported", "qualified") and cfg.get("claim_repair_attempts", 1):
            repair_prompt = cfg.get("claim_repair_prompt", "semantic_claim_repair")
            repair_inputs = {"finding": draft["claim"], "citations": inputs["citations"], "review": support.model_dump()}
            try:
                repair = await ctx.llm(repair_inputs, schema=ClaimRepair, prompt=repair_prompt,
                    profile=cfg.get("claim_repair_profile", "extract"), unit=draft["story_id"] + ":repair")
                if isinstance(repair, Abstain):
                    pending(ctx, draft["story_id"], repair.reason)
                    continue
                if not repair.parsed.claim.strip():
                    withhold_claim(ctx, draft, {"verdict": "withheld_by_repair",
                        "reason": "The repair model returned no supported useful claim.",
                        "review": support.model_dump(), "limitations": repair.parsed.limitations,
                        "call": receipt(ctx, repair, repair_prompt, repair_inputs)})
                    continue
                if repair.parsed.claim.strip():
                    corrected = repair.parsed
                    draft = {**draft, "claim": corrected.claim, "output": {**draft["output"],
                        "claim": corrected.claim, "investment_take": corrected.investment_take,
                        "ai_team_take": corrected.ai_team_take, "data_limitations": corrected.limitations},
                        "claim_repair": {"original_claim": inputs["claim"], "review": support.model_dump(),
                            "call": receipt(ctx, repair, repair_prompt, repair_inputs)}}
                    reassessed = await assess(ctx, [draft])
                    refreshed = apply_assessment(ctx, reassessed)
                    if not refreshed:
                        pending(ctx, draft["story_id"], "repaired claim assessment pending")
                        continue
                    draft = refreshed[0]
                    inputs = {**inputs, "claim": draft["claim"], "assessment": draft.get("research_decision")}
                    result = await ctx.llm(inputs, schema=Support, prompt=prompt,
                        profile=cfg.get("judge_profile", "judge_a"), unit=draft["story_id"] + ":repaired")
                    if isinstance(result, Abstain):
                        pending(ctx, draft["story_id"], result.reason)
                        continue
                    support = result.parsed
            except Exception as exc:
                pending(ctx, draft["story_id"], f"claim repair unavailable:{type(exc).__name__}")
                continue
        if support.verdict == "unsupported":
            withhold_claim(ctx, draft, {**support.model_dump(), "call": receipt(ctx, result, prompt, inputs)})
            continue
        if support.verdict == "uncertain":
            pending(ctx, draft["story_id"], support.reason)
            continue
        resolved(ctx, draft["story_id"])
        draft["judge"] = {"issues": [], "verdict": support.verdict, "reason": support.reason,
                          "call": receipt(ctx, result, prompt, inputs)}
        draft["output"]["data_limitations"] = list(dict.fromkeys([
            *draft["output"].get("data_limitations", []), *support.limitations]))
        out.append(draft)
    return out


async def route(ctx, insight_ids: list[str]) -> list[dict]:
    """Comparative LLM selection, stored per audience. No semantic rule fallback or hidden type exclusions."""
    cfg, decisions = settings(ctx), []
    from services.workspaces.runtime import resolved_settings
    with ctx.session() as db:
        audiences = resolved_settings(db).get("audiences") or []
        rows = list(db.scalars(select(Insight).where(Insight.id.in_(insight_ids or []),
            Insight.namespace == ctx.namespace, Insight.status.in_(("verified", "caveated", "published")))
            .order_by(Insight.available_at.desc(), Insight.id)))
        from services.evidence.snapshots import as_of as snapshot_as_of
        from services.evidence.snapshots import for_evidence
        from services.evidence.store import get_many
        candidates = []
        for finding in rows:
            from services.insights.recovery import reuse_for
            reused = reuse_for(db, finding, ctx.run_id, ctx.clock, ctx.namespace) if finding.run_id != ctx.run_id else None
            if finding.run_id != ctx.run_id and reused is None:
                pending(ctx, finding.id, "existing finding lacks exact current recovery proof")
                continue
            source_context = []
            for eid, ev in get_many(db, finding.evidence_ids).items():
                if ev.kind != "quote" or not ev.source_item_id or not ev.available_at or ev.available_at > ctx.clock.as_of:
                    continue
                source = for_evidence(db, ev, as_of=ctx.clock.as_of)
                if ctx.clock.mode == "retrospective":
                    item = db.get(SourceItem, ev.source_item_id)
                    source = snapshot_as_of(db, item, ctx.clock) if item else None
                    if source is None or (ev.meta or {}).get("source_content_hash") != source.content_hash:
                        continue
                if source is None:
                    continue
                source_context.append({"evidence_id": eid, "quote": ev.value,
                    "source_url": ev.url,
                    "source_published_at": source.published_at.isoformat() if source.published_at else None,
                    "evidence_available_at": ev.available_at.isoformat(),
                    "retrospective": (source.meta or {}).get("retrospective")})
            if not source_context:
                pending(ctx, finding.id, "No clock-eligible source context for audience selection")
                continue
            candidates.append({"id": finding.id, "claim": finding.claim, "source_context": source_context,
                "assessment": reused.detail["assessment"] if reused else (finding.features or {}).get("research_decision"),
                "takes": reused.detail["takes"] if reused else finding.audience_takes,
                "change_kind": finding.change_kind,
                "falsifier": reused.detail.get("falsifier") if reused else finding.falsifier,
                **({"recovery_receipt_id": reused.id} if reused else {})})
    limit = max(1, min(1000, int(cfg["ranking_max_candidates"])))
    if len(candidates) > limit:
        ctx.notes["pending_selection_capacity"] = len(candidates) - limit
    candidates = candidates[:limit]
    batch = max(1, min(50, int(cfg["ranking_batch"])))
    jobs = []
    prompt = cfg["ranking_prompt"]
    for audience in audiences:
        for offset in range(0, len(candidates), batch):
            group = candidates[offset:offset + batch]
            inputs = {"audience": audience, "findings": group, "as_of": ctx.clock.as_of.isoformat()}
            jobs.append((audience, offset, group, inputs))

    async def select_batch(job):
        audience, _, group, inputs = job
        try:
            schema = exact_id_schema(Ranking, RankedFinding, field="items", id_field="id",
                                     identifiers=[item["id"] for item in group])
            return await ctx.llm(inputs, schema=schema, prompt=prompt, profile=cfg.get("ranking_profile", "triage"),
                                 unit=audience["id"] + ':' + sha256([i["id"] for i in group])[:16])
        except Exception as exc:
            return Abstain(reason=f"ranking unavailable:{type(exc).__name__}")

    concurrency = max(1, min(int(cfg.get("routing_concurrency", 1)), 32))
    results = []
    for start in range(0, len(jobs), concurrency):
        results.extend(await asyncio.gather(*(select_batch(job) for job in jobs[start:start + concurrency])))
    ctx.notes.update(routing_concurrency=concurrency, routing_model_batches=len(jobs))
    prompt_ref = None
    # Only model awaits run concurrently. Apply decisions in exactly the original
    # audience/batch order so one finding's audience state cannot lose another write.
    for (audience, offset, group, inputs), result in zip(jobs, results):
        if isinstance(result, Abstain):
            for finding in group:
                pending(ctx, finding["id"], result.reason)
            continue
        answers = {a.id: a for a in result.parsed.items}
        if set(answers) != {i["id"] for i in group} or len(answers) != len(result.parsed.items):
            for finding in group:
                pending(ctx, finding["id"], "ranking omitted or duplicated findings")
            continue
        if prompt_ref is None:
            prompt_ref = ctx.prompt(prompt).ref
        # Every entry in this result has the same call/input provenance. Copy the
        # flat receipt per trace so later mutations cannot alias another finding.
        batch_receipt = {"version": VERSION, "call_id": result.call_id, "model": result.model,
                         "prompt_ref": prompt_ref, "input_digest": sha256(inputs),
                         "as_of": ctx.clock.as_of.isoformat(), "run_id": ctx.run_id}
        with ctx.session() as db:
            # Visibility predicates trigger costly JIT compilation for tiny
            # indexed reads; keep the exact scoped queries and fresh checks.
            db.execute(text("SET LOCAL jit = off"))
            # Preserve the ORM's workspace/visibility predicates while paying
            # their query cost once for this exact successful model result.
            flagged = {row.insight_id: row for row in db.scalars(select(WhyFlagged).where(
                WhyFlagged.insight_id.in_([entry.id for entry in result.parsed.items])))}
            for rank, entry in enumerate(result.parsed.items):
                ins = db.get(Insight, entry.id)
                from services.verify.ledger import append as ledger_append
                from services.verify.ledger import payload_matches
                if not payload_matches(db, ins):
                    pending(ctx, ins.id, "finding changed after publication review")
                    continue
                candidate = next(item for item in group if item["id"] == ins.id)
                recovery_id = candidate.get("recovery_receipt_id")
                if recovery_id:
                    from services.insights.recovery import reuse_for
                    fresh_reuse = reuse_for(db, ins, ctx.run_id, ctx.clock, ctx.namespace)
                    if fresh_reuse is None or fresh_reuse.id != recovery_id:
                        pending(ctx, ins.id, "recovery proof changed after audience selection")
                        continue
                trace = {**entry.model_dump(), "rank": offset + rank + 1, "rule": "llm_selection",
                         "call": dict(batch_receipt), **({"recovery_receipt_id": recovery_id} if recovery_id else {})}
                wf = flagged.get(ins.id)
                if wf:
                    wf.routing = {**(wf.routing or {}), audience["id"]: trace}
                ins.features = {**(ins.features or {}), "audience_selection": {
                    **((ins.features or {}).get("audience_selection") or {}), audience["id"]: trace}}
                ledger_append(db, ins, "gated", prompt_keys=[prompt_ref])
                # Retain/investigate are explicit model choices, not a code-inferred suppression.
                decisions.append({"insight_id": ins.id, "audience": audience["id"],
                                  "decision": entry.decision, "rule": "llm_selection", "hold_until": None})
    expected = {audience["id"] for audience in audiences}
    completed = {entry["insight_id"] for entry in decisions if
        {d["audience"] for d in decisions if d["insight_id"] == entry["insight_id"]} == expected}
    with ctx.session() as db:
        completed_stories = list(db.scalars(select(Insight.story_id).where(Insight.id.in_(completed))))
    for story_id in completed_stories:
        resolved(ctx, story_id)
    return decisions


def verify_integrity(ctx, drafts: list[dict]) -> list[dict]:
    """Validate byte/reference integrity only; semantic quantities, scope and entailment go to the model judge."""
    out = []
    for d in drafts or []:
        if d.get("abstained") or d.get("skipped"):
            pending(ctx, d.get("story_id", "unknown"), d.get("reason", "extraction unavailable"))
            continue
        output = d["output"]
        if not output.get("relevant", True) or output.get("type") == "other":
            with ctx.session() as db:
                suppress.log(db, unit_kind="story", unit_id=d["story_id"], step=ctx.step_id,
                             rule="llm:reader_irrelevant", reason="Reader found no relevant supported development", run_id=ctx.run_id)
            continue
        if d.get("type_errors"):
            pending(ctx, d["story_id"], "invalid structured extraction:" + "; ".join(d["type_errors"])[:200])
            continue
        citations = [{"text": f["claim"], "quote": f["quote"], "entity": f.get("entity"),
                      "ev": f["ev"], "status": "ok", "source_context": [f["quote"]]}
                     for f in d.get("facts") or [] if f.get("verbatim") and f.get("ev")]
        if not citations:
            pending(ctx, d["story_id"], "no citation with a verbatim source passage")
            continue
        resolved(ctx, d["story_id"])
        out.append({**d, "claim": output["claim"], "citations": citations,
                    "evidence_ids": list(dict.fromkeys(e for c in citations for e in c["ev"])),
                    "forecast": output.get("forecast"), "type": output["type"],
                    "entities": output.get("entities") or [], "themes": output.get("themes") or [], "review": []})
    ctx.notes.update({"integrity_checked": len(drafts or []), "accepted_for_model_review": len(out)})
    return out


class SynthesisFact(Strict):
    claim: str = Field(max_length=400)
    evidence_id: str
    quote: str = Field(max_length=600)


class SynthesisFinding(Strict):
    claim: str = Field(max_length=400)
    based_on: list[str] = Field(default_factory=list, max_length=12)
    entities: list[str] = Field(default_factory=list, max_length=20)
    facts: list[SynthesisFact] = Field(min_length=1, max_length=8)
    investment_take: str = Field(max_length=500)
    ai_team_take: str = Field(max_length=500)
    falsifier: str = Field(max_length=300)
    limitations: list[str] = Field(default_factory=list, max_length=8)


class Synthesis(Strict):
    insights: list[SynthesisFinding] = Field(default_factory=list, max_length=3)
    no_finding_reason: str = Field(default="", max_length=700)


async def analyse(ctx, incoming: list[str]) -> list[str]:
    """Captured-source investigation followed by separately reviewed, evidence-bound synthesis."""
    import json

    from services.evidence import store as evidence
    from services.insights import steps
    from services.insights.schema import ReaderOutput
    from services.verify.quotes import is_verbatim

    cfg = settings(ctx)
    if ctx.params.get("analyst") is False:
        ctx.notes["synthesis"] = {"deferred_until_period_complete": True, "reason": "analyst disabled for this batch"}
        return incoming
    since = ctx.clock.as_of - timedelta(days=int(cfg.get("analysis_window_days", 14)))
    with ctx.session() as db:
        query = select(Insight).where(Insight.namespace == ctx.namespace,
            Insight.available_at > since, Insight.available_at <= ctx.clock.as_of,
            Insight.status.in_(("verified", "caveated", "published")), Insight.type != "analyst_synthesis",
            Insight.features["research_decision"].is_not(None))
        if ctx.params.get("analysis_finding_ids") is not None:
            query = query.where(Insight.id.in_(ctx.params["analysis_finding_ids"]))
        rows = list(db.scalars(query.order_by(Insight.available_at.desc(), Insight.id)
            .limit(max(1, min(150, int(cfg.get("analysis_findings", 30)))))))
        if not rows:
            ctx.notes["synthesis"] = {"pending": "no supported findings in this namespace yet"}
            return incoming
        if ctx.clock.mode == "retrospective":
            from services.workflow.clock import parse_dt
            def decision_time(row):
                call = ((row.features or {}).get("research_decision") or {}).get("call") or {}
                return parse_dt(call.get("as_of"))
            rows = [r for r in rows if (stamp := decision_time(r)) is not None and stamp <= ctx.clock.as_of]
        aside = list(db.scalars(select(Story).where(Story.namespace == ctx.namespace,
            Story.available_at > since, Story.available_at <= ctx.clock.as_of,
            Story.triage["semantic_action"].astext.in_(("aggregate", "investigate", "uncertain", "retain")))
            .order_by(Story.available_at.desc()).limit(max(0, min(100, int(cfg.get("analysis_aside", 20)))))))
        ids = {eid for r in rows for eid in r.evidence_ids}
        evs = evidence.get_many(db, ids)
        ev_text = {eid: ev.value if isinstance(ev.value, str) else json.dumps(ev.value, default=str)
                   for eid, ev in evs.items() if ev.kind == "quote" and ev.source_item_id
                   and ev.available_at and ev.available_at <= ctx.clock.as_of}
        inputs = {"findings": [{"id": r.id, "claim": r.claim, "entities": r.entities,
                               "evidence": [eid for eid in r.evidence_ids if eid in ev_text]} for r in rows],
                  "retained_observations": [{"id": s.id, "title": s.title, "annotation": s.triage} for s in aside],
                  "evidence": [{"id": eid, "text": text[:4000], "source_id": evs[eid].source_item_id,
                      "url": evs[eid].url, "published_at": evs[eid].published_at.isoformat() if evs[eid].published_at else None,
                      "available_at": evs[eid].available_at.isoformat() if evs[eid].available_at else None,
                      "retrospective": (evs[eid].meta or {}).get("retrospective")}
                      for eid, text in ev_text.items()],
                  "as_of": ctx.clock.as_of.isoformat()}
        known_entities = {e for r in rows for e in r.entities}
        based_ids = {r.id for r in rows}
        investigation_story_ids = sorted({r.story_id for r in rows if r.story_id} | {s.id for s in aside})
    if cfg.get("investigation_enabled", False):
        from services.insights.investigation import investigate
        try:
            enriched_inputs = await investigate(ctx, inputs, ev_text, investigation_story_ids, cfg)
        except Exception as exc:
            enriched_inputs = Abstain("investigation_unavailable", type(exc).__name__)
        if isinstance(enriched_inputs, Abstain):
            pending(ctx, "investigation", enriched_inputs.reason + ":" + enriched_inputs.detail)
            return incoming
        inputs = enriched_inputs
        disposition = inputs["investigation"]["disposition"]
        if disposition == "no_finding":
            ctx.notes["synthesis"] = {"created": 0, "mode": "captured_source_agent",
                "no_finding_reason": inputs["investigation"]["conclusion"], "decision_owner": "investigation_model"}
            return incoming
        if disposition == "needs_evidence":
            pending(ctx, "investigation", inputs["investigation"]["conclusion"])
            return incoming
    else:
        inputs["investigation"] = {"status": "disabled_by_configuration", "tools_used": False}
    prompt = cfg.get("analysis_prompt", "semantic_synthesis")
    try:
        result = await ctx.llm(inputs, schema=Synthesis, prompt=prompt, profile=cfg.get("analysis_profile", "orchestrator"), unit=sha256(inputs)[:24])
    except Exception as exc:
        pending(ctx, "synthesis", f"model unavailable:{type(exc).__name__}")
        return incoming
    if isinstance(result, Abstain):
        pending(ctx, "synthesis", result.reason)
        return incoming
    drafts = []
    for proposal in result.parsed.insights:
        if set(proposal.based_on) - based_ids or not proposal.based_on or set(proposal.entities) - known_entities:
            pending(ctx, "synthesis", "unbound finding/entity reference")
            continue
        if any(f.evidence_id not in ev_text or not is_verbatim(f.quote, ev_text[f.evidence_id]) for f in proposal.facts):
            pending(ctx, "synthesis", "unbound or non-verbatim evidence")
            continue
        sid = "sto_syn_" + sha256([ctx.namespace, proposal.claim, sorted(proposal.based_on)])[:24]
        with ctx.session() as db:
            cited_evidence = evidence.get_many(db, [fact.evidence_id for fact in proposal.facts])
            synthesis_source_ids = sorted({ev.source_item_id for ev in cited_evidence.values() if ev.source_item_id})
            if db.get(Story, sid) is None:
                db.add(Story(id=sid, namespace=ctx.namespace, pack=ctx.view.pack, run_id=ctx.run_id,
                    title=proposal.claim, entities=proposal.entities, available_at=ctx.clock.as_of,
                    first_seen_at=ctx.clock.as_of, last_seen_at=ctx.clock.as_of,
                    triage={"semantic_action": "extract", "synthesis": receipt(ctx, result, prompt, inputs),
                            "synthesis_source_ids": synthesis_source_ids}))
        output = ReaderOutput(relevant=True, type="analyst_synthesis", claim=proposal.claim,
            entities=proposal.entities, investment_take=proposal.investment_take, ai_team_take=proposal.ai_team_take,
            falsifier=proposal.falsifier, data_limitations=proposal.limitations[:6]).model_dump(mode="json")
        facts = [{"claim": f.claim, "quote": f.quote, "ev": [f.evidence_id], "verbatim": True} for f in proposal.facts]
        drafts.append({"story_id": sid, "output": output, "facts": facts, "relevant": True, "item_ids": [],
                       "prompt_ref": ctx.prompt(prompt).ref, "reader_call_id": result.call_id,
                       "reader_model": result.model, "reader_run_id": ctx.run_id})
    verified = verify_integrity(ctx, drafts)
    assessed = await assess(ctx, verified)
    enriched = steps.features(ctx, assessed)
    accepted = apply_assessment(ctx, enriched)
    supported = await judge(ctx, accepted)
    created = steps.revise_store(ctx, supported)
    ctx.notes["synthesis"] = {"created": len(created), "no_finding_reason": result.parsed.no_finding_reason,
                               "call": receipt(ctx, result, prompt, inputs),
                               "mode": "captured_source_agent" if cfg.get("investigation_enabled", False) else "evidence_only"}
    return list(dict.fromkeys([*incoming, *created]))
