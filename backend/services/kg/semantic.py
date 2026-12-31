"""Evidence-bound LLM attribution. Embeddings retrieve candidates, never decide identity."""
from __future__ import annotations

import asyncio
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from db.kg_models import Affiliation, Identity, Node
from db.platform_models import Connection, SourceItem
from db.types import now, sha256


class Attribution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str
    status: Literal["resolved", "unresolved"]
    entities: list[str] = Field(default_factory=list, max_length=20)
    author_entity: str | None = None
    source_kind: Literal["official", "personal", "third_party", "unknown"]
    reason: str = Field(max_length=1200)
    evidence_quotes: list[str] = Field(default_factory=list, max_length=8)
    discovered_names: list[str] = Field(default_factory=list, max_length=8)


class AttributionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[Attribution]


def attribution_quote_field(source: dict, quote: str) -> str | None:
    """Locate exact evidence in the immutable fields actually supplied to the reader."""
    if not quote:
        return None
    if quote in (source.get("title") or ""):
        return "title"
    if quote in (source.get("text") or ""):
        return "body"
    if quote == source.get("url"):
        return "url"
    return None


class IdentityDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["same", "different", "unresolved"]
    reason: str = Field(min_length=1, max_length=1600)
    evidence: list[str] = Field(min_length=1, max_length=12)


def configuration(db):
    from services.config.store import ConfigView
    from services.workspaces.runtime import resolve
    runtime = resolve(db)
    view = ConfigView(db=db, pack=runtime.default_pack)
    body = view.body("pack", runtime.default_pack)
    return dict(body.get("research_decisions") or {})


def enabled(db):
    return configuration(db).get("mode") == "llm"


async def attribute_items(ctx, item_ids: list[str]) -> list[str]:
    """Attribute only model-decided items; failed decisions stay retryable, not suppressed."""
    from services.evidence.snapshots import as_of
    from services.features import embeddings

    cfg = {**(ctx.view.body("pack", ctx.view.pack).get("research_decisions") or {}),
           **(ctx.params.get("research_decisions") or {})}
    prompt_key = cfg.get("attribution_prompt", "kg_attribution")
    batch_size = max(1, min(int(cfg.get("attribution_batch_size", 8)), 20))
    candidate_limit = max(1, min(int(cfg.get("attribution_candidates", 12)), 40))
    text_chars = max(1000, min(int(cfg.get("attribution_text_chars", 7000)), 120000))
    candidate_hints = cfg.get("attribution_candidate_ids") or []
    if not isinstance(candidate_hints, list) or len(candidate_hints) > 20 or any(not isinstance(k, str) for k in candidate_hints):
        raise ValueError("Attribution candidate hints must be at most twenty Directory IDs")
    with ctx.session() as db:
        cutoff = ctx.clock.as_of
        # A retrospective corpus may predate its import into the Directory. Current
        # record names are reference context, not proof of historical affiliations.
        reference_cutoff = ctx.clock.capture_cutoff if ctx.clock.mode == "retrospective" else cutoff
        nodes = list(db.scalars(select(Node).where(Node.redirect_to.is_(None),
            Node.created_at <= reference_cutoff,
            Node.kind.in_(("lab", "person", "org", "private_company", "issuer"))).order_by(Node.id)))
        candidates = {n.id: {"id": n.id, "name": n.name, "kind": n.kind,
            "aliases": (n.attrs or {}).get("aliases", []), "identities": [], "affiliations": []} for n in nodes}
        for i in db.scalars(select(Identity).where(Identity.recorded_at <= reference_cutoff,
                (Identity.superseded_at.is_(None)) | (Identity.superseded_at > reference_cutoff))):
            if i.node_id in candidates:
                candidates[i.node_id]["identities"].append({"platform": i.platform, "handle": i.handle})
        for a in db.scalars(select(Affiliation).where(Affiliation.recorded_at <= cutoff,
                (Affiliation.valid_from.is_(None)) | (Affiliation.valid_from <= cutoff),
                (Affiliation.valid_to.is_(None)) | (Affiliation.valid_to > cutoff),
                (Affiliation.superseded_at.is_(None)) | (Affiliation.superseded_at > cutoff))):
            if a.person_id in candidates:
                candidates[a.person_id]["affiliations"].append({"org": a.org_id, "role": a.role,
                    "from": str(a.valid_from), "to": str(a.valid_to)})
        rows = []
        for item in db.scalars(select(SourceItem).where(SourceItem.item_id.in_(item_ids))):
            visible = as_of(db, item, ctx.clock)
            if visible is None:
                continue
            connection = db.get(Connection, item.connection_id)
            rows.append({"item_id": item.item_id, "title": visible.title, "text": (visible.text or "")[:text_chars],
                "url": visible.url, "authors": visible.authors, "source": visible.connector_type,
                "directory_context": "later-captured reference identities; not historical role evidence"
                    if ctx.clock.mode == "retrospective" else "current",
                "channel_entity": (connection.meta or {}).get("entity") if connection else None})
    ids = list(candidates)
    # One embedding cohort prevents comparisons between incompatible fallback models.
    texts = [str(candidates[k]) for k in ids] + [f"{r['title']} {r['text'][:1500]}" for r in rows]
    cohort = embeddings.embed_batch(texts) if texts else None
    for offset, row in enumerate(rows):
        nearest = sorted(range(len(ids)), key=lambda k: -embeddings.cosine(
            cohort.vectors[k], cohort.vectors[len(ids) + offset]))[:candidate_limit] if ids else []
        chosen = list(dict.fromkeys([row["channel_entity"], *candidate_hints, *[ids[k] for k in nearest]]))
        row["candidates"] = [candidates[k] for k in chosen if k in candidates]
    accepted = []
    attributed_entities = {}
    concurrency = max(1, min(int(cfg.get("attribution_concurrency", 1)), 32))
    batches = [rows[start:start + batch_size] for start in range(0, len(rows), batch_size)]
    async def read_batch(batch):
        from services.llm.types import Abstain
        try:
            return await ctx.llm({"items": batch}, prompt=prompt_key, profile=cfg.get("attribution_profile", "triage"),
                                  schema=AttributionBatch, unit=sha256(batch)[:20])
        except Exception as exc:
            return Abstain(reason=f"model unavailable:{type(exc).__name__}")
    results = []
    for start in range(0, len(batches), concurrency):
        results.extend(await asyncio.gather(*(read_batch(batch) for batch in batches[start:start + concurrency])))
    for batch, result in zip(batches, results):
        parsed = {r.item_id: r for r in result.parsed.items} if hasattr(result, "parsed") else {}
        with ctx.session() as db:
            for source in batch:
                item = db.get(SourceItem, source["item_id"])
                decision = parsed.get(item.item_id)
                allowed = {c["id"] for c in source["candidates"]}
                errors = []
                if decision is None:
                    errors.append("missing_item_decision")
                else:
                    if not set(decision.entities) <= allowed:
                        errors.append("unknown_entity_id")
                    if decision.author_entity is not None and decision.author_entity not in decision.entities:
                        errors.append("author_not_in_attributed_entities")
                    if decision.status == "resolved" and not decision.evidence_quotes:
                        errors.append("resolved_without_evidence_quote")
                    if decision.status == "unresolved" and decision.entities:
                        errors.append("unresolved_with_entity_assignment")
                    if not all(attribution_quote_field(source, q) for q in decision.evidence_quotes):
                        errors.append("quote_not_in_source")
                valid = not errors
                record = {"status": "pending", "reason": getattr(result, "reason", "invalid_or_missing_decision"),
                          "validation_errors": errors,
                          "directory_context": source["directory_context"],
                          "input_hash": sha256(source), "prompt": ctx.prompt(prompt_key).ref,
                          "observed_at": now().isoformat()}
                if valid:
                    record.update(decision.model_dump())
                    record["model"] = result.model
                    record["call_id"] = result.call_id
                    record["quote_provenance"] = [{"quote": quote,
                        "quoted_field": attribution_quote_field(source, quote)} for quote in decision.evidence_quotes]
                    item.entities = decision.entities
                    attributed_entities[item.item_id] = list(decision.entities)
                    accepted.append(item.item_id)
                    if item.connector_type == "arxiv":
                        item.meta = {**(item.meta or {}), "author_resolution": {
                            "version": "llm-author/v1", "person": source["channel_entity"],
                            "decision": "same" if decision.author_entity == source["channel_entity"] else "queue",
                            "reason": decision.reason}}
                    for name in decision.discovered_names:
                        from services.kg.discovery import add_candidate
                        add_candidate(db, kind="person", name=name, source="llm_attribution",
                            evidence={"item_id": item.item_id, "url": item.url,
                                "quotes": decision.evidence_quotes, "reason": decision.reason},
                            features={"semantic_decision": True})
                item.meta = {**(item.meta or {}), "semantic_attribution": record}
    ctx.params["_attributed_entities"] = attributed_entities
    ctx.notes["attribution"] = {"accepted": len(accepted), "pending": len(item_ids) - len(accepted),
                                "pending_item_ids": [iid for iid in item_ids if iid not in set(accepted)],
                                "mode": "llm", "embedding": cohort.metadata() if cohort else None}
    return accepted


async def resolve_register(db):
    """Embeddings shortlist record pairs; a configured model decides identity, never a similarity threshold."""
    from db.kg_models import ResolutionJudgement
    from services.config.store import ConfigView
    from services.features import embeddings
    from services.kg import resolve
    from services.kg.adjudicate import record_evidence
    from services.llm import gateway
    from services.llm.prompts import parse
    from services.workspaces.runtime import resolve as workspace_runtime

    pack = workspace_runtime(db).default_pack
    view = ConfigView(db=db, pack=pack)
    cfg = view.body("pack", pack).get("research_decisions") or {}
    prompt = parse(view.body("prompt", cfg.get("identity_prompt", "kg_identity")))
    limit = max(1, min(int(cfg.get("identity_pair_limit", 20)), 200))
    records = [record_evidence(db, n.id) for n in db.scalars(select(Node).where(
        Node.kind == "person", Node.redirect_to.is_(None)).order_by(Node.id))]
    records = [r for r in records if r]
    cohort = embeddings.embed_batch([str(r) for r in records])
    pairs = set()
    for i in range(len(records)):
        near = sorted((j for j in range(len(records)) if j != i), key=lambda j:
            -embeddings.cosine(cohort.vectors[i], cohort.vectors[j]))[:3]
        pairs.update(tuple(sorted((i, j))) for j in near)
    decided = {(r.a, r.b) for r in db.scalars(select(ResolutionJudgement).where(
        ResolutionJudgement.verdict.in_(("same", "not_same"))))}
    out = {"mode": "llm", "records": len(records), "considered": 0, "merged": 0, "different": 0, "pending": 0}
    for i, j in sorted(pairs):
        a, b = sorted((records[i], records[j]), key=lambda r: r["id"])
        if (a["id"], b["id"]) in decided:
            continue
        if out["considered"] >= limit:
            out["pending"] += 1
            continue
        out["considered"] += 1
        result = await gateway.call(cfg.get("identity_profile", "triage"), prompt, {"a": a, "b": b}, schema=IdentityDecision,
            view=view, ref={"workflow": "kg.resolve", "step": "identity", "unit": f"{a['id']}|{b['id']}"})
        if not hasattr(result, "parsed") or result.parsed.verdict == "unresolved":
            out["pending"] += 1
            continue
        d = result.parsed
        evidence = [{"decision": d.model_dump(), "model": result.model, "prompt": prompt.ref,
                     "call_id": result.call_id, "input_hash": sha256([a, b])}]
        resolve.judge(db, a["id"], b["id"], "same" if d.verdict == "same" else "not_same",
                      by="llm:kg_identity", evidence=evidence)
        if d.verdict == "same":
            from services.kg import register
            winner, loser = sorted((a["id"], b["id"]), key=lambda key: (db.get(Node, key).created_at, key))
            if register.resolve_id(db, winner) != register.resolve_id(db, loser):
                register.merge(db, loser, winner, actor="llm:kg_identity", evidence=evidence, rationale=d.reason)
                out["merged"] += 1
        else:
            out["different"] += 1
        db.commit()
    return out
