"""A bounded model-directed investigation over captured, scoped source versions.

The model chooses tools and relevance. Code enforces read boundaries, exact quotes,
clock eligibility, budgets, and auditable action receipts. No network tools exist.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from db.insight_models import Story, StoryItem
from db.platform_models import SourceItem
from db.types import sha256
from services.evidence import snapshots, store
from services.llm.budget import current_step_budget, step_budget
from services.llm.types import Abstain


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Literal["search_sources", "read_source", "read_evidence", "capture_quote", "finish"]
    reason: str = Field(min_length=1, max_length=500)
    disposition: Literal["continue", "synthesize", "no_finding", "needs_evidence"] = "continue"
    query: str = Field(default="", max_length=400)
    source_id: str = Field(default="", max_length=200)
    evidence_id: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0, le=2000000)
    quote: str = Field(default="", max_length=1600)


@contextmanager
def bounded_budget(cap):
    """Narrow the active budget without losing parent spend accounting."""
    parent = current_step_budget()
    if parent is None:
        with step_budget(cap, label="investigation"):
            yield
    else:
        old = parent.cap_usd
        parent.cap_usd = min(old, parent.spent_usd + cap)
        try:
            yield
        finally:
            parent.cap_usd = old


def chronology(source):
    return {"url": source.url, **{name: value.isoformat() if value else None for name in
        ("published_at", "available_at", "first_seen_at", "fetched_at")
        for value in [getattr(source, name, None)]},
        "stored_context": {key: str(source.meta[key])[:1200] for key in (
            "older_source_year", "coverage_limitation", "publication_date_status", "retrospective")
            if key in (source.meta or {})}}


def source_pool(ctx, story_ids, limit):
    clock = ctx.clock if ctx.clock.is_replay else replace(ctx.clock, mode="replay")
    with ctx.session() as db:
        # Caller supplied only same-namespace eligible stories; join retains workspace scope.
        ids = list(db.scalars(select(StoryItem.item_id).join(Story, Story.id == StoryItem.story_id).where(
            StoryItem.story_id.in_(story_ids), Story.namespace == ctx.namespace, Story.available_at <= ctx.clock.as_of)
                              .distinct().order_by(StoryItem.item_id).limit(limit + 1)))
        sources = {}
        for identifier in ids[:limit]:
            item = db.get(SourceItem, identifier)
            if item is None or (item.meta or {}).get("deleted"):
                continue
            source = snapshots.as_of(db, item, clock)
            if source is not None:
                sources[identifier] = source
    return sources, len(ids) > limit


async def investigate(ctx, inputs, ev_text, story_ids, cfg):
    """Return an enlarged citation dossier or explicit pending; never fabricate a fallback."""
    from services.features import embeddings
    from services.insights.semantic import receipt

    prompt = cfg.get("investigation_prompt", "semantic_investigation")
    rounds = max(1, min(12, int(cfg.get("investigation_rounds", 6))))
    chars = max(1000, min(16000, int(cfg.get("investigation_read_chars", 8000))))
    limit = max(1, min(150, int(cfg.get("investigation_source_limit", 60))))
    top_k = max(1, min(12, int(cfg.get("investigation_search_limit", 6))))
    quote_cap = max(1, min(12, int(cfg.get("investigation_quote_limit", 6))))
    budget = max(0, min(1.0, float(cfg.get("investigation_budget_usd", .05))))
    sources, capacity = source_pool(ctx, story_ids, limit)
    catalog = [{"id": sid, "title": (source.title or "")[:300], "chronology": chronology(source)}
               for sid, source in sources.items()]
    trace = []
    ctx.notes["investigation"] = {"mode": "captured_source_agent", "network_tools": False,
        "source_candidates": len(sources), "candidate_capacity_limited": capacity,
        "max_rounds": rounds, "budget_usd": budget, "actions": trace, "status": "running"}

    def failure(reason, detail=""):
        ctx.notes["investigation"].update(status="pending", reason=reason, detail=detail)
        return Abstain(reason, detail)

    observations, read_ranges, additions = [], {}, {}
    context = {"as_of": ctx.clock.as_of.isoformat(), "clock": ctx.clock.to_dict(),
        "findings": inputs["findings"], "retained_observations": inputs["retained_observations"],
        "sources": catalog, "evidence_catalog": [{key: value for key, value in item.items() if key != "text"}
            for item in inputs["evidence"]],
        "limits": {"rounds": rounds, "read_chars": chars, "quote_limit": quote_cap,
                   "candidate_capacity_limited": capacity}}
    with bounded_budget(budget):
        for turn in range(rounds):
            request = {"context": context, "observations": observations, "rounds_remaining": rounds - turn}
            try:
                result = await ctx.llm(request, schema=Action, prompt=prompt,
                    profile=cfg.get("investigation_profile", "orchestrator"), unit=f"investigate:{turn}:{sha256(request)[:12]}")
            except Exception as exc:
                return failure("investigation_unavailable", type(exc).__name__)
            if isinstance(result, Abstain):
                return failure(result.reason, result.detail)
            action = result.parsed
            entry = {"action": action.model_dump(), "call": receipt(ctx, result, prompt, request)}
            trace.append(entry)
            if action.tool == "finish" and action.disposition == "continue":
                output = {"error": "Finish requires an explicit synthesize, no_finding, or needs_evidence disposition."}
                entry["result"] = output
                observations.append({"tool": "finish", "result": output})
                continue
            if action.tool == "finish":
                entry["result"] = {"status": "finished", "disposition": action.disposition, "new_quotes": len(additions)}
                ctx.notes["investigation"].update(status="completed", disposition=action.disposition, new_quotes=len(additions))
                return {**inputs, "investigation": {"disposition": action.disposition, "conclusion": action.reason, "observations": observations},
                    "evidence": [*inputs["evidence"], *[{"id": eid, "text": value, "chronology": meta}
                        for eid, (value, meta) in additions.items()]]}
            output = {}
            if action.tool == "search_sources":
                if not action.query.strip():
                    output = {"error": "A retrieval query is required."}
                elif sources:
                    ids = list(sources)
                    batch = embeddings.embed_batch([action.query, *[
                        (sources[sid].title or "") + "\n" + (sources[sid].text or "")[:1200] for sid in ids]])
                    if batch.backend != "fastembed":
                        return failure("embedding_unavailable", "Investigation retrieval requires configured embeddings; no hash fallback.")
                    ranked = sorted(zip(ids, batch.vectors[1:], strict=True),
                        key=lambda row: float(row[1] @ batch.vectors[0]), reverse=True)[:top_k]
                    output = {"matches": [{"source_id": sid, "title": sources[sid].title,
                        "chronology": chronology(sources[sid])} for sid, _ in ranked],
                        "retrieval_only": True, "embedding": batch.metadata()}
                else:
                    output = {"matches": [], "coverage": "No eligible sources in this bounded candidate pool."}
            elif action.tool == "read_evidence":
                if action.evidence_id not in ev_text:
                    output = {"error": "Evidence is outside the scoped eligible dossier."}
                else:
                    metadata = next((item for item in inputs["evidence"] if item["id"] == action.evidence_id), {})
                    output = {**{key: value for key, value in metadata.items() if key != "text"},
                              "evidence_id": action.evidence_id, "text": ev_text[action.evidence_id][:chars],
                              "truncated": len(ev_text[action.evidence_id]) > chars}
            elif action.source_id not in sources:
                output = {"error": "Source is outside the scoped eligible candidate pool."}
            elif action.tool == "read_source":
                source = sources[action.source_id]
                text = source.text or ""
                end = min(len(text), action.offset + chars)
                read_ranges.setdefault(action.source_id, []).append((action.offset, end))
                output = {"source_id": action.source_id, "text": text[action.offset:end],
                    "offset": action.offset, "next_offset": end if end < len(text) else None,
                    "total_chars": len(text), "content_hash": source.content_hash, "chronology": chronology(source)}
            elif action.tool == "capture_quote":
                source = sources[action.source_id]
                start = next((position for lo, hi in read_ranges.get(action.source_id, [])
                    if (position := (source.text or "").find(action.quote, lo, hi)) >= 0), -1) if action.quote.strip() else -1
                end = start + len(action.quote)
                if len(additions) >= quote_cap:
                    output = {"error": "Quote capture capacity reached."}
                elif start < 0 or not any(lo <= start and end <= hi for lo, hi in read_ranges.get(action.source_id, [])):
                    output = {"error": "Quote must be an exact substring of a source passage already read in this investigation."}
                else:
                    with ctx.session() as db:
                        current = db.get(SourceItem, action.source_id)
                        current = snapshots.as_of(db, current, ctx.clock) if current else None
                        if current is None or any(getattr(current, key, None) != getattr(source, key, None)
                            for key in ("content_hash", "text", "published_at", "available_at", "url")):
                            return failure("source_changed", "Source differs from the agent's immutable read version.")
                        ev = store.put(db, kind="quote", value=action.quote, source_item_id=action.source_id,
                            span=(start, end), producer="step:insights.analyse:investigation", run_id=ctx.run_id,
                            published_at=source.published_at, available_at=source.available_at,
                            meta={"investigation_call_id": result.call_id, "investigation_prompt": ctx.prompt(prompt).ref})
                        identifier = ev.id
                    ev_text[identifier] = action.quote
                    additions[identifier] = (action.quote, chronology(source))
                    output = {"evidence_id": identifier, "source_id": action.source_id, "quote": action.quote,
                              "span": [start, end], "chronology": chronology(source)}
            entry["result_digest"] = sha256(output)
            entry["result"] = {key: value for key, value in output.items() if key not in ("text", "quote")}
            observations.append({"tool": action.tool, "arguments": action.model_dump(), "result": output})
    ctx.notes["investigation"]["status"] = "pending_round_limit"
    return failure("investigation_round_limit", "The agent did not finish within the configured action budget.")
