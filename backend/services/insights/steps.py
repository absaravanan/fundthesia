"""Generic insight-pipeline steps (HARNESS flow A). No domain logic here: every pack-specific choice —
prompts, readers, insight types, rules, audiences, caps — is read from the active pack's config.

    sync → normalise → cluster → prefilter → triage → extract → verify(T1–T2) → rate → features → gates_tier
         → judge → revise → publish_gate → post → route (+ implications) → alert → send → decision_log
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, text

from db.insight_models import Alert, Extraction, FollowUp, Insight, Story, WhyFlagged
from db.platform_models import Connection, SourceItem
from db.types import new_id, now, sha256
from services.evidence import store as evidence
from services.insights import attribute, revise, semantic, stories, suppress
from services.insights import features as feat
from services.insights import rules as rules_mod
from services.insights.prefilter import Prefilter
from services.insights.products import alert as alert_render
from services.insights.route import route as route_decisions
from services.insights.schema import ReaderOutput, TriageBatch, type_validator
from services.llm.types import Abstain
from services.verify import citations as t1
from services.verify import dates as t2_dates
from services.verify import numbers as t2_numbers
from services.verify import quotes as t2_quotes
from services.verify.ledger import append as ledger_append
from services.verify.ledger import forward_anchor, freeze_alert, freeze_forecast
from services.workflow.step import DataError, StepContext, step

READER_BY_KIND = {"filing": "filing_reader", "page_change": "page_reader", "entity_added": "page_reader",
                  "entity_changed": "page_reader", "tweet": "post_reader", "post": "post_reader",
                  "video": "transcript_reader"}
MAX_READER_CHARS = 24_000


def _pack_cfg(ctx: StepContext) -> dict[str, Any]:
    return ctx.view.body("pack", ctx.view.pack) if ctx.view.has("pack", ctx.view.pack) else {}


def _rules(ctx: StepContext, key: str) -> dict[str, Any]:
    return ctx.view.body("rules", key)


# ---------------------------------------------------------------------------
# 1. sync (live only) and normalise
# ---------------------------------------------------------------------------


@step("insights.sync", input="None", output="dict")
async def sync(ctx: StepContext, inp: Any) -> dict:
    """Sync the pack's enabled connections (live runs only; replays read what is stored)."""
    if ctx.clock.is_replay or ctx.params.get("skip_sync"):
        return {"skipped": "replay" if ctx.clock.is_replay else "skip_sync"}
    from infra.connectors.runtime import sync_connection

    with ctx.session() as db:
        ids = [c for c, tags in db.execute(select(Connection.connection_id, Connection.tags).where(
            Connection.is_enabled.is_(True))) if ctx.view.pack in (tags or [])]
    sem = asyncio.Semaphore(int(ctx.params.get("sync_concurrency", 4)))

    async def one(cid: str) -> tuple[str, str]:
        async with sem:
            try:
                r = await sync_connection(cid, trigger="workflow")
                return cid, r["status"]
            except Exception as exc:  # noqa: BLE001 - a broken source is an ops event, not a run failure
                return cid, f"failed: {exc}"[:200]

    res = dict(await asyncio.gather(*(one(c) for c in ids)))
    ctx.notes["synced"] = len(res)
    return {"connections": len(res), "failed": [c for c, s in res.items() if s.startswith("failed")]}


# Items one normalise run selects; a larger window is reported in the step notes as ``over_cap``.
MAX_NORMALISE_ITEMS = 50_000


@step("insights.analyse", kind="agent", config_deps=("pack/*", "prompt/*"),
      cacheable=False,
      input="list[insight_id]", output="list[insight_id]")
async def semantic_analysis(ctx: StepContext, insight_ids: Any) -> list[str]:
    """Investigate captured sources and synthesize findings through configured model decisions."""
    incoming = [value for value in insight_ids if isinstance(value, str)] if isinstance(insight_ids, list) else []
    if not semantic.enabled(ctx):
        ctx.notes["synthesis"] = {"skipped": "model-owned synthesis is not enabled for this pack"}
        return incoming
    return await semantic.analyse(ctx, incoming)


@step("insights.intake", kind="llm", critical=True, unit_kind="item", input="list[item_id]", output="list[item_id]",
      config_deps=("pack/*", "prompt/*"), cacheable=False)
async def intake(ctx: StepContext, item_ids: Any) -> list[str]:
    """Reusable model intake, also usable alone to measure admission and cost."""
    from services.ingest.intake import screen
    selected = item_ids if isinstance(item_ids, list) else ctx.params.get("source_item_ids")
    if selected is None:
        raise DataError("Model intake requires an explicit immutable source selection")
    return await screen(ctx, selected)


@step("insights.normalise", kind="llm", critical=True, unit_kind="item", input="None", output="list[item_id]",
      config_deps=("pack/*", "prompt/*"), cacheable=False)
async def normalise(ctx: StepContext, inp: Any) -> list[str]:
    """Select visible items in the window, attribute entities, embed; returns item ids to cluster."""
    start, end = ctx.clock.window()
    with ctx.session() as db:
        q = select(SourceItem.item_id).where(SourceItem.available_at.is_not(None), SourceItem.available_at > start,
                                             SourceItem.available_at <= end,
                                             SourceItem.kind.notin_(("price_bar", "site_section")))
        if not ctx.clock.is_replay:  # live: also undated-but-new items are not dropped silently
            q = select(SourceItem.item_id).where(
                ((SourceItem.available_at > start) & (SourceItem.available_at <= end))
                | ((SourceItem.available_at.is_(None)) & (SourceItem.first_seen_at > start)),
                SourceItem.kind.notin_(("price_bar", "site_section")))
        if ctx.clock.mode == "retrospective":
            from services.evidence.snapshots import ids_in_window
            eligible = ids_in_window(db, ctx.clock, item_ids=ctx.params.get("source_item_ids"))
            q = select(SourceItem.item_id).where(SourceItem.item_id.in_(eligible),
                SourceItem.kind.notin_(("price_bar", "site_section")))
        if ctx.params.get("source_item_ids") is not None:
            q = q.where(SourceItem.item_id.in_(ctx.params["source_item_ids"]))
        cap = int(ctx.params.get("max_items", MAX_NORMALISE_ITEMS))
        in_window = db.scalar(select(func.count()).select_from(q.subquery()))
        # Newest first, so a capped run keeps the freshest items; the rest are reported, not silently dropped.
        ids = list(db.execute(q.order_by(SourceItem.available_at.desc().nulls_last(), SourceItem.item_id)
                              .limit(cap)).scalars())
        if ctx.clock.is_replay and ctx.clock.mode != "retrospective":
            from services.evidence.snapshots import ids_in_window
            ids = list(dict.fromkeys([*ids, *ids_in_window(db, ctx.clock, item_ids=ctx.params.get("source_item_ids"))]))
            if ctx.params.get("source_item_ids") is not None:
                requested = set(ctx.params["source_item_ids"])
                ids = [iid for iid in ids if iid in requested]
            ids = ids[:cap]
        from services.workflow.trace import snapshot as trace_snapshot
        ctx.notes.setdefault("trace", {"version": 1})["read_inputs"] = trace_snapshot(ids, "list[item_id]")
        ctx.notes.update({"in_window": in_window, "selected": len(ids), "over_cap": max(0, in_window - len(ids))})
    with ctx.session() as db:
        from services.evidence.snapshots import as_of
        captured = []
        for item in db.execute(select(SourceItem).where(SourceItem.item_id.in_(ids))).scalars():
            row = as_of(db, item, ctx.clock)
            if row is not None:
                captured.append({"id": row.item_id, "content_hash": row.content_hash, "raw_id": row.raw_id,
                                 "text_digest": sha256(row.text or "")})
        captured.sort(key=lambda value: value["id"])
        pinned = ctx.params.get("_source_manifest")
        if pinned is not None and pinned != captured:
            raise DataError("source snapshots differ from the pinned replay manifest")
        ctx.params["_source_manifest"] = captured
    if semantic.enabled(ctx):
        if semantic.settings(ctx).get("intake_enabled", False):
            from services.ingest.intake import screen
            ids = await screen(ctx, ids)
        from services.kg.semantic import attribute_items as attribute_items_llm
        accepted = await attribute_items_llm(ctx, ids)
        with ctx.session() as db:
            from services.evidence.snapshots import as_of
            items = [snapshot for item in db.scalars(select(SourceItem).where(SourceItem.item_id.in_(accepted)))
                     if (snapshot := as_of(db, item, ctx.clock)) is not None]
            stories.embed_items(db, items)
        attribution_map = ctx.params.get("_attributed_entities") or {}
        ctx.notes["semantic_attribution"] = {row["id"]: {**row, "entities": attribution_map[row["id"]]}
            for row in captured if row["id"] in accepted and row["id"] in attribution_map}
        ctx.notes.update({"selected": len(ids), "attributed": len(accepted)})
        return accepted
    claimed = ctx.claim(ids)
    with ctx.session() as db:
        items = list(db.execute(select(SourceItem).where(SourceItem.item_id.in_(claimed))).scalars())
        from services.kg.paper_authors import resolve_items
        ctx.notes["paper_authors"] = dict(resolve_items(db, items))
        attribute.attribute_items(db, items)
        stories.embed_items(db, items)
        for i in claimed:
            ctx.finish(i, "done", db=db)
    ctx.notes.update({"in_window": len(ids), "new": len(claimed)})
    return claimed


@step("insights.cluster", kind="llm", prompt="semantic_cluster", config_deps=("pack/*", "prompt/semantic_cluster"), input="list[item_id]", output="list[story_id]")
async def cluster(ctx: StepContext, item_ids: list[str]) -> list[str]:
    """Model-owned event assignment for configured packs; legacy packs retain their original path."""
    if semantic.enabled(ctx):
        return await semantic.cluster(ctx, item_ids)
    with ctx.session() as db:
        items = list(db.execute(select(SourceItem).where(SourceItem.item_id.in_(item_ids or []))).scalars())
        if ctx.clock.is_replay:
            from services.evidence.snapshots import as_of
            items = [snapshot for item in items if (snapshot := as_of(db, item, ctx.clock)) is not None]
        res = stories.cluster(db, items, run_id=ctx.run_id, namespace=ctx.namespace)
    ctx.notes.update({"new_stories": res["new"], "joined": res["joined"]})
    return res["story_ids"]


# ---------------------------------------------------------------------------
# 2. prefilter and triage (the noise gates)
# ---------------------------------------------------------------------------


@step("insights.prefilter", unit_kind="story", config_deps=("rules/prefilter", "pack/*"), input="list[story_id]",
      output="list[story_id]")
def prefilter(ctx: StepContext, story_ids: list[str]) -> list[str]:
    """Legacy prefilter; model-owned packs pass candidates to semantic annotation without keyword exclusions."""
    if semantic.enabled(ctx):
        ctx.notes["decision_owner"] = "llm_triage"
        return list(dict.fromkeys(story_ids or []))
    pf = Prefilter(_rules(ctx, "prefilter"))
    kept, dropped = [], 0
    for sid in ctx.claim(story_ids or []):
        with ctx.session() as db:
            s = db.get(Story, sid)
            text = " ".join(f"{i.title or ''} {(i.text or '')[:3000]}" for i in stories.members(db, sid))
            r = pf.score(text, s.entities or [])
            if r.keep:
                kept.append(sid)
            else:
                dropped += 1
                s.status = "suppressed"
                suppress.log(db, unit_kind="story", unit_id=sid, step=ctx.step_id, rule="prefilter", reason=r.reason,
                             detail={"score": r.score, **r.detail}, run_id=ctx.run_id)
            ctx.finish(sid, "done" if r.keep else "dropped", drop_reason=None if r.keep else r.reason, db=db)
    ctx.notes.update({"kept": len(kept), "dropped": dropped})
    return kept


@step("insights.triage", kind="llm", prompt="triage", profile="triage", unit_kind="story", retries=1,
      config_deps=("pack/*", "prompt/semantic_triage"),
      input="list[story_id]", output="list[story_id]")
async def triage(ctx: StepContext, story_ids: list[str]) -> list[str]:
    """Cheap model, batches of 20, constrained labels; fail-open (an abstained batch passes as notable)."""
    if semantic.enabled(ctx):
        return await semantic.triage(ctx, story_ids)
    claimed = ctx.claim(story_ids or [])
    keep_labels = set(ctx.params.get("triage_keep", ["notable", "material"]))
    kept: list[str] = []
    batch_size = int(ctx.params.get("triage_batch", 20))
    for i in range(0, len(claimed), batch_size):
        batch = claimed[i:i + batch_size]
        with ctx.session() as db:
            rows = [{"id": sid, "title": db.get(Story, sid).title[:200],
                     "text": " ".join((m.text or "")[:400] for m in stories.members(db, sid)[:3]),
                     "entities": db.get(Story, sid).entities[:5]} for sid in batch]
        res = await ctx.llm({"items": rows}, schema=TriageBatch)
        labels: dict[str, dict] = {}
        if isinstance(res, Abstain):
            labels = {sid: {"label": "notable", "p_material": None, "reason": f"fail-open: {res.reason}"} for sid in batch}
            ctx.notes["fail_open_batches"] = ctx.notes.get("fail_open_batches", 0) + 1
        else:
            labels = {t.id: t.model_dump() for t in res.parsed.items}
        cost = 0.0 if isinstance(res, Abstain) else res.cost_usd / max(len(batch), 1)
        with ctx.session() as db:
            for sid in batch:
                lab = labels.get(sid) or {"label": "notable", "p_material": None, "reason": "fail-open: missing label"}
                s = db.get(Story, sid)
                s.triage = lab
                if lab["label"] in keep_labels:
                    kept.append(sid)
                else:
                    s.status = "suppressed"
                    suppress.log(db, unit_kind="story", unit_id=sid, step=ctx.step_id, rule=f"triage:{lab['label']}",
                                 reason=lab.get("reason") or lab["label"], detail=lab, run_id=ctx.run_id)
                ctx.finish(sid, "done" if lab["label"] in keep_labels else "dropped", cost_usd=cost,
                           drop_reason=None if lab["label"] in keep_labels else f"triage:{lab['label']}", db=db)
    ctx.notes.update({"kept": len(kept), "dropped": len(claimed) - len(kept)})
    return kept


# ---------------------------------------------------------------------------
# 3. extract (tool-less readers, fan-out per story)
# ---------------------------------------------------------------------------


def reader_for(items: list[SourceItem]) -> str:
    kinds = [READER_BY_KIND.get(i.kind) for i in items]
    for r in ("filing_reader", "transcript_reader", "page_reader", "post_reader"):
        if r in kinds and kinds.count(r) * 2 >= len(kinds):
            return r
    return "news_reader"


@step("insights.extract", kind="llm", profile="extract", unit_kind="story", retries=1,
      config_deps=("insight_type/*",), input="story_id", output="draft")
async def extract(ctx: StepContext, story_id: str) -> dict:
    """One tool-less reader call per story; strict schema; quotes become evidence only if verbatim."""
    with ctx.session() as db:
        source_members = (semantic.visible_members(ctx, db, story_id) if semantic.enabled(ctx) else stories.members(db, story_id))
        items = sorted(source_members, key=lambda i: (i.available_at or i.first_seen_at or now()))
        items = [i for i in items if ctx.clock.visible(i)]
        if not items:
            return {"story_id": story_id, "abstained": True, "reason": "no_visible_sources"}
        story = db.get(Story, story_id)
        reader = (semantic.settings(ctx).get("reader_prompt") or reader_for(items)) if semantic.enabled(ctx) else reader_for(items)
        types = {r.key: r.body for r in ctx.view.list("insight_type")}
        docs, used = [], 0
        reader_limit = (max(4000, min(120000, int(semantic.settings(ctx).get("reader_context_chars", MAX_READER_CHARS))))
                        if semantic.enabled(ctx) else MAX_READER_CHARS)
        source_limit = reader_limit if len(items) == 1 else reader_limit // 2
        requested = ctx.params.get("source_item_ids")
        selected_ids = set(requested) if requested is not None else None

        def defer_source(item_id):
            # Old story context outside this selected batch is a visible coverage
            # limit, not an unmapped failure of every currently selected source.
            key = ("reader_deferred_sources" if selected_ids is None or item_id in selected_ids
                   else "reader_deferred_context_sources")
            ctx.notes.setdefault(key, []).append(item_id)

        for omitted in items[8:]:
            defer_source(omitted.item_id)
        for it in items[:8]:
            text = f"[doc {it.item_id}] {it.title or ''}\nURL: {it.url or ''}\n{(it.text or '')}"
            remaining = reader_limit - used
            if remaining <= 0:
                defer_source(it.item_id)
                continue
            chunk = text[:min(source_limit, remaining)]
            if len(chunk) < len(text):
                ctx.notes.setdefault("reader_truncated_sources", []).append(it.item_id)
                chunk += "\n[Source text truncated by configured context budget; treat omitted content as unknown.]"
            docs.append(chunk)
            used += len(chunk)
        theses = [{"id": r.body["id"], "title": r.body["title"]} for r in ctx.view.list("thesis")]
        inputs = {"documents": "\n\n".join(docs), "entities": story.entities[:12],
                  "insight_types": [{"id": k, "notes": v["text"][:400]} for k, v in types.items()],
                  "theses": theses}
    claimed = bool(ctx.claim([story_id]))
    if not claimed and not semantic.enabled(ctx):
        return {"story_id": story_id, "skipped": True}
    # Model-owned pipelines can resume a failed downstream stage through the gateway's content cache.
    res = await ctx.llm(inputs, schema=ReaderOutput, prompt=reader, unit=story_id)
    with ctx.session() as db:
        ext = Extraction(id=new_id("ext"), story_id=story_id, item_ids=[i.item_id for i in items], reader=reader,
                         prompt_ref=ctx.prompt(reader).ref, run_id=ctx.run_id,
                         status="abstain" if isinstance(res, Abstain) else "ok",
                         abstain_reason=res.reason if isinstance(res, Abstain) else None,
                         output=None if isinstance(res, Abstain) else res.parsed.model_dump(mode="json"),
                         insight_type=None if isinstance(res, Abstain) else res.parsed.type)
        db.add(ext)
        if isinstance(res, Abstain):
            suppress.log(db, unit_kind="story", unit_id=story_id, step=ctx.step_id, rule="extract_abstain",
                         reason=res.reason, detail={"detail": res.detail}, run_id=ctx.run_id)
            if claimed:
                ctx.finish(story_id, "failed" if semantic.enabled(ctx) else "abstained", drop_reason=res.reason, db=db)
            return {"story_id": story_id, "abstained": True, "reason": res.reason}
        out: ReaderOutput = res.parsed
        type_errors = []
        if out.type in types and types[out.type]["front"].get("schema"):
            type_errors = [e.message for e in type_validator(types[out.type]).iter_errors(out.type_fields)][:5]
        facts = []
        for f in out.facts:
            src = next((i for i in items if t2_quotes.is_verbatim(f.quote, i.text or "")), None)
            ev_id = None
            if src is not None:
                ev_id = evidence.put(db, kind="quote", value=f.quote, source_item_id=src.item_id,
                                     span=t2_quotes.locate(f.quote, src.text or ""), producer=f"step:{ctx.step_id}",
                                     run_id=ctx.run_id).id
            facts.append({**f.model_dump(), "ev": [ev_id] if ev_id else [], "verbatim": src is not None})
        if out.unregistered_names:
            from infra import outbox

            for name in ([] if ctx.clock.is_replay or ctx.private else out.unregistered_names[:5]):
                outbox.emit(db, "unregistered_name", {"name": name, "kind": "person", "insight_id": story_id})
        if claimed:
            ctx.finish(story_id, "done", cost_usd=res.cost_usd, db=db)
    return {"story_id": story_id, "item_ids": [i.item_id for i in items], "extraction_id": ext.id, "reader": reader,
            "prompt_ref": ext.prompt_ref, "output": out.model_dump(mode="json"), "facts": facts,
            "type_errors": type_errors, "relevant": out.relevant,
            "reader_call_id": res.call_id, "reader_model": res.model, "reader_run_id": ctx.run_id}


# ---------------------------------------------------------------------------
# 4. verify T1–T2 (code)
# ---------------------------------------------------------------------------


@step("insights.verify", input="list[draft]", output="list[draft]")
def verify(ctx: StepContext, drafts: list[dict]) -> list[dict]:
    """T1 citations; T2 verbatim quotes, number drift, dates ≤ as_of, tickers on the exposure map."""
    if semantic.enabled(ctx):
        return semantic.verify_integrity(ctx, drafts)
    from services.kg.queries import exposure_tickers

    out, quote_checks = [], []
    with ctx.session() as db:
        allowed = exposure_tickers(db, ctx.clock.as_of)
        for d in drafts or []:
            if d.get("abstained") or d.get("skipped"):
                continue
            sid, o = d["story_id"], d["output"]
            if not d.get("relevant", True) or o["type"] == "other":
                suppress.log(db, unit_kind="story", unit_id=sid, step=ctx.step_id, rule="reader_irrelevant",
                             reason="reader marked the story not relevant", run_id=ctx.run_id)
                continue
            quote_checks += [f["verbatim"] for f in d["facts"]]
            claims = [{"text": f["claim"], "ev": f["ev"], "quote": f["quote"], "entity": f.get("entity")}
                      for f in d["facts"]]
            pack_ids = [e for f in d["facts"] for e in f["ev"]]
            res = t1.check(claims, pack_ids)
            if res.refused:  # every quote failed: still record which claim lost its citation and why
                res.claims = [{**c, "ev": [], "status": "struck", "reason": "quote is not verbatim in the source"
                               if c.get("quote") else "no verified citation"} for c in claims]
            for c in res.claims:
                # Bind quantities to the cited document's immutable subject context. A short
                # quote need not repeat the subject, but a different document cannot support it.
                import re
                contexts = []
                entity = (c.get("entity") or "").split(":")[-1].replace("_", " ").casefold()
                for eid in c["ev"]:
                    ev = evidence.get(db, eid)
                    snapshot = ((ev.meta or {}).get("quote_snapshot") or {}) if ev else {}
                    text = snapshot.get("text") or c.get("quote") or ""
                    paragraphs = re.split(r"(?<=[.!?])\s+|\n", text)
                    contexts.extend(part for part in paragraphs if not entity or entity in part.casefold())
                bound = t2_numbers.check_text(c["text"], contexts)
                if c["status"] == "ok" and any(r.verdict == "redact" for r in bound):
                    c["status"], c["reason"] = "struck", "numeric claim not supported by its cited subject context"
                if c["status"] == "ok" and (t2_dates.invalid_dates(c["text"]) or t2_dates.future_dates(c["text"], ctx.clock.as_of)):
                    c["status"], c["reason"] = "struck", "invalid or future claim date"
                c["source_context"] = contexts
                if c["status"] == "struck":
                    suppress.log(db, unit_kind="claim", unit_id=sid, step=ctx.step_id, rule="t2_number_drift" if c["reason"].startswith("numeric") else "t2_quote_not_verbatim"
                                 if c.get("quote") else "t1_no_citation", reason=c["reason"],
                                 detail={"claim": c["text"][:300], "quote": (c.get("quote") or "")[:300]},
                                 run_id=ctx.run_id)
            if not any(c["status"] == "ok" for c in res.claims):
                suppress.log(db, unit_kind="story", unit_id=sid, step=ctx.step_id, rule="t1_no_citation",
                             reason=res.reason, run_id=ctx.run_id)
                prev = revise.latest_for_story(db, sid)
                if prev is not None and prev.status in ("verified", "caveated", "published"):
                    # a later verification of the same story failed: the earlier insight is retracted
                    r = revise.retract(db, prev.id, reason=f"later verification failed: {res.reason}"[:300],
                                       trigger="verify_failed", run_id=ctx.run_id, as_of=ctx.clock.as_of)
                    if r is not None:
                        ctx.notes.setdefault("retracted", []).append(r.id)
                continue
            pack_vals = [text for c in res.claims if c["status"] == "ok" for text in c.get("source_context", [c["quote"]])]
            pack_ids = list(dict.fromkeys(e for c in res.claims if c["status"] == "ok" for e in c["ev"]))
            drift = t2_numbers.check_text(o["claim"], pack_vals)
            claim_text, redacted = t2_numbers.redact_sentences(o["claim"], drift)
            if redacted:
                suppress.log(db, unit_kind="claim", unit_id=sid, step=ctx.step_id, rule="t2_number_drift",
                             reason="number not supported by evidence", run_id=ctx.run_id,
                             detail={"numbers": [r.number.text for r in drift if r.verdict == "redact"]})
            if not claim_text.strip():
                continue
            future = t2_dates.future_dates(claim_text, ctx.clock.as_of)
            if future or t2_dates.invalid_dates(claim_text):
                suppress.log(db, unit_kind="claim", unit_id=sid, step=ctx.step_id, rule="t2_future_date",
                             reason="date after cutoff or invalid/ambiguous date", run_id=ctx.run_id)
                continue
            forecast = o.get("forecast")
            named = [forecast["ticker"]] if forecast else []
            off = t2_dates.off_map_tickers(claim_text, allowed, explicit=named)
            if off:
                suppress.log(db, unit_kind="claim", unit_id=sid, step=ctx.step_id, rule="t2_off_map_ticker",
                             reason=f"tickers not on an exposure path: {', '.join(off)}", run_id=ctx.run_id)
                if forecast and forecast["ticker"].upper() in off:
                    forecast = None
            out.append({**d, "claim": claim_text, "citations": res.claims, "evidence_ids": pack_ids,
                        "forecast": forecast, "type": o["type"], "entities": o.get("entities") or [],
                        "themes": o.get("themes") or [],
                        "review": [r.number.text for r in drift if r.verdict == "review"]})
    ctx.notes["quote_verification_rate"] = t2_quotes.rate(quote_checks)
    ctx.notes["quotes_checked"] = len(quote_checks)
    ctx.notes["dropped"] = len([d for d in drafts or [] if not d.get("abstained")]) - len(out)
    return out


# ---------------------------------------------------------------------------
# 4b. rate (LLM-rated scoring inputs; code turns them into a score in gates_tier)
# ---------------------------------------------------------------------------


@step("insights.rate", kind="llm", prompt="rate_insight", profile="triage", input="list[draft]",
      output="list[draft]")
async def rate(ctx: StepContext, drafts: list[dict]) -> list[dict]:
    """Cheap model rates materiality, novelty (vs recent similar claims), investment and AI-team relevance on a fixed
    0–3 rubric. Fail-open: an abstained or failed rating leaves the draft unrated (tiering falls back to the rules)."""
    if semantic.enabled(ctx):
        return await semantic.assess(ctx, drafts)
    from services.insights import rate as rate_mod
    from services.workspaces.runtime import resolved_settings

    out: list[dict] = []
    if ctx.params.get("rate") is False:
        ctx.notes["skipped"] = "disabled"
        return [{**d, "ratings": None, "rating_status": "disabled"} for d in drafts or []]
    with ctx.session() as db:
        audiences = rate_mod.audience_context(resolved_settings(db).get("audiences") or [])
    rated = abstained = 0
    for d in drafts or []:
        d = {**d, "ratings": None}
        try:
            with ctx.session() as db:
                similar = rate_mod.recent_similar_claims(db, d.get("claim") or "", ctx.clock.as_of,
                                                         namespace=ctx.namespace, story_id=d.get("story_id"),
                                                         k=int(ctx.params.get("rate_similar_k", 5)))
            res = await ctx.llm(rate_mod.rating_inputs(d, similar, audiences), schema=rate_mod.InsightRating,
                                unit=d.get("story_id"))
        except Exception as exc:  # noqa: BLE001 - a rating is an optional input; never drop the draft
            d["rating_status"] = f"error: {type(exc).__name__}"[:120]
            abstained += 1
            out.append(d)
            continue
        if isinstance(res, Abstain):
            d["rating_status"] = f"abstained: {res.reason}"[:120]
            abstained += 1
        else:
            d["ratings"] = rate_mod.ratings_from(res.parsed)
            d["rating_status"] = "rated"
            d["rating_call"] = {"call_id": res.call_id, "model": res.model, "similar": len(similar)}
            rated += 1
        out.append(d)
    ctx.notes.update({"rated": rated, "abstained": abstained})
    return out


def _drafts_in(inp: Any) -> list[dict]:
    """``features`` reads the rated drafts, or the verified drafts when ``rate`` abstained as a whole (budget,
    schema drift): ratings are optional inputs, so a failed rating step must never drop the verified drafts."""
    if isinstance(inp, dict) and "story_id" not in inp:
        rated = inp.get("rate")
        return list(rated) if isinstance(rated, list) else list(inp.get("verify") or [])
    return list(inp or [])


# ---------------------------------------------------------------------------
# 5. features, gates and tier (ZEN)
# ---------------------------------------------------------------------------


def _resolve_entities(db, names: list[str], *, as_of) -> tuple[list[str], bool]:
    from db.kg_models import Node
    from services.insights.retained import at
    from services.verify.quotes import normalise
    rows = list(db.scalars(select(Node).order_by(Node.id).limit(5001)))
    if len(rows) > 5000:
        return [], False
    profiles = [profile for node in rows if (profile := at(node, as_of)) is not None and not profile.redirect_to]
    resolved, complete = [], True
    for name in names:
        candidates = [profile for profile in profiles if profile.id == name or normalise(profile.name).casefold() == normalise(name).casefold()]
        if len(candidates) != 1:
            complete = False
            continue
        resolved.append(candidates[0].id)
    return list(dict.fromkeys(resolved)), complete


@step("insights.features", input="list[draft]", output="list[draft]")
def features(ctx: StepContext, drafts: Any) -> list[dict]:
    """Deterministic features: source tier, corroboration, novelty, exposure, person tier (+ the rated inputs)."""
    out = []
    with ctx.session() as db:
        # Avoid measured JIT compilation of bounded, permission-scoped reads.
        db.execute(text("SET LOCAL jit = off"))
        for d in _drafts_in(drafts):
            story = db.get(Story, d["story_id"])
            items = (semantic.visible_members(ctx, db, d["story_id"]) if semantic.enabled(ctx) else
                     [item for item in stories.members(db, d["story_id"]) if ctx.clock.visible(item)])
            d["entities"], d["entity_resolution_complete"] = _resolve_entities(db, d.get("entities") or [], as_of=ctx.clock.as_of)
            f = feat.compute(db, story=story, items=items, draft=d, as_of=ctx.clock.as_of)
            d["exposure_paths"] = f.pop("_paths")
            d["evidence_ids"] = list(dict.fromkeys([*d.get("evidence_ids", []), f["exposure_method"]["authority_evidence_id"]]))
            if "rating_status" in d:  # nested so number badges never treat a rating as a computed number
                f["rating"] = {"status": d["rating_status"], "ratings": d.get("ratings"),
                               "call": d.get("rating_call")}
            # Embedding novelty is unknown when the window holds no earlier insight (a cold start or a single
            # backfill batch). Fall back to the rated novelty (0-3 → 0-1) so the materiality rows that test novelty
            # can fire; the source is recorded so the trace shows which one was used.
            f["novelty_source"] = "embedding" if f.get("novelty") is not None else None
            rated_nov = ((d.get("ratings") or {}).get("novelty") or {}).get("score")
            if f.get("novelty") is None and isinstance(rated_nov, (int, float)):
                f["novelty"], f["novelty_source"] = round(rated_nov / 3, 4), "rated"
            # Rated 0-3 inputs exposed to the materiality table (null without ratings, so those rows don't fire).
            for key, name in (("rated_materiality", "materiality"), ("rated_ai_relevance", "ai_team_relevance")):
                score = ((d.get("ratings") or {}).get(name) or {}).get("score")
                f[key] = score if isinstance(score, int) else None
            d["features"] = f
            out.append(d)
    return out


@step("insights.gates_tier", config_deps=("rules/gates", "rules/materiality", "rules/scoring"), input="list[draft]",
      output="list[draft]")
def gates_tier(ctx: StepContext, drafts: list[dict]) -> list[dict]:
    """Gates drop with the row that fired; materiality assigns the tier with its one-line rationale; when the draft
    carries ratings, the scoring formula (``rules/scoring``) may move that tier by one step."""
    if semantic.enabled(ctx):
        return semantic.apply_assessment(ctx, drafts)
    from services.insights import rate as rate_mod

    gates, mat = _rules(ctx, "gates"), _rules(ctx, "materiality")
    scoring = _rules(ctx, "scoring") if ctx.view.has("rules", "scoring") else None
    version = f"{rules_mod.SEMANTICS_VERSION}-g{rules_mod.rules_hash(gates)}-m{rules_mod.rules_hash(mat)}"
    if scoring is not None:
        version += f"-s{rules_mod.rules_hash(scoring)}"
    scoring_cfg = rate_mod.scoring_config(scoring) if scoring is not None else None
    moved = 0
    out = []
    with ctx.session() as db:
        for d in drafts or []:
            f = d["features"]
            g = rules_mod.evaluate(gates, f)
            if (g.first.get("action") or "pass") == "drop":
                suppress.log(db, unit_kind="story", unit_id=d["story_id"], step=ctx.step_id,
                             rule=f"gates:{g.rows[0] if g.rows else '?'}", reason=g.first.get("reason") or "gate",
                             detail={"features": f}, run_id=ctx.run_id)
                continue
            m = rules_mod.evaluate(mat, f)
            d["tier"] = m.first.get("tier") or "low"
            d["tier_rationale"] = m.first.get("rationale") or ""
            d["score_version"] = version
            d["trace"] = {"gates": {"rows": g.rows, "engine": g.engine}, "materiality": {
                "row": m.rows[0] if m.rows else None, "rationale": d["tier_rationale"], "inputs": m.inputs,
                "engine": m.engine}}
            d["order_key"] = [f.get("corroboration") or 0, f.get("novelty") or 0]
            if scoring_cfg is not None:
                tier, s = rate_mod.adjust_tier(d["tier"], f, (f.get("rating") or {}).get("ratings"), scoring_cfg)
                if s is not None:
                    d["trace"]["materiality"]["scoring"] = s
                    f["rating"] = {**(f.get("rating") or {}), "score": s["score"], "base_tier": s["base_tier"],
                                   "move": s["move"], "formula": s["formula"]}
                    d["order_key"].append(s["score"])
                    if tier != d["tier"]:
                        moved += 1
                        d["tier_rationale"] = (f"{d['tier_rationale']} (rated score {s['score']:.2f}: "
                                               f"{s['move']} from {d['tier']})")
                        d["trace"]["materiality"]["rationale"] = d["tier_rationale"]
                        d["tier"] = tier
            out.append(d)
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    out.sort(key=lambda d: (order.get(d["tier"], 9), -(d["order_key"][2] if len(d["order_key"]) > 2 else 0),
                            -d["order_key"][0], -d["order_key"][1]))
    ctx.notes["rating_moved_tiers"] = moved
    return out


# ---------------------------------------------------------------------------
# 6. revise (store the insight), route, alert, send, decision log
# ---------------------------------------------------------------------------


@step("insights.revise", input="list[draft]", output="list[insight_id]")
def revise_store(ctx: StepContext, drafts: list[dict]) -> list[str]:
    """Create the insight or a new revision (update / correction / retraction) with why-flagged and ledger rows."""
    ids = []
    from services.workspaces.audiences import reader_takes
    from services.workspaces.runtime import resolved_settings
    with ctx.session() as db:
        audiences = resolved_settings(db)["audiences"]
        for d in drafts or []:
            o = d["output"]
            rev, sup, kind, material = revise.plan_full(db, d["story_id"], claim=d["claim"],
                                                        correction=o.get("correction_of_earlier"), tier=d["tier"],
                                                        entities=d["entities"])
            if kind == "unchanged":
                if semantic.enabled(ctx):
                    from services.insights.recovery import record_reuse
                    prior = db.get(Insight, sup)
                    citations, _ = _number_badges(db, d)
                    reused = record_reuse(ctx, db, prior, d, citations=citations,
                                          takes=reader_takes(audiences, o)) if prior else None
                    if reused is not None:
                        ids.append(prior.id)
                        ctx.notes.setdefault("reused_findings", []).append({"insight_id": prior.id, "receipt_id": reused.id})
                    else:
                        reason = "unchanged finding requires exact eligible recovery proof"
                        ctx.notes.setdefault("pending", []).append({"unit": d["story_id"], "reason": reason})
                        story = db.get(Story, d["story_id"])
                        story.triage = {**(story.triage or {}), "pending_stages": {
                            **((story.triage or {}).get("pending_stages") or {}), ctx.step_id: reason}}
                continue
            if semantic.enabled(ctx):
                material = ["model:material_change"] if d["research_decision"]["material_change"] else []
            features = {**d["features"], "review_numbers": list(d.get("review") or []), "material_change": material,
                        "support_review": d.get("judge")}
            citations, badges = _number_badges(db, d)
            features["number_badges"] = badges
            story = db.get(Story, d["story_id"])
            gaps = []
            from db.data_models import CoverageGap

            for gap in db.execute(select(CoverageGap).where(CoverageGap.resolved_at.is_(None)).limit(20)).scalars():
                if gap.subject in d["entities"] or gap.source in d.get("item_ids", []):
                    gaps.append({"source": gap.source, "reason": gap.reason})
            ins = Insight(
                namespace=ctx.namespace, id=new_id("ins"), story_id=d["story_id"], pack=ctx.view.pack, type=d["type"], claim=d["claim"],
                entities=d["entities"], citations=citations, evidence_ids=d["evidence_ids"],
                exposure_paths=d["exposure_paths"], thesis_impacts=[t for t in o.get("thesis_impacts", [])],
                forecast=d.get("forecast"), falsifier=o.get("falsifier"), swing_factor=o.get("swing_factor"),
                audience_takes=reader_takes(audiences, o),
                technical_detail=o.get("technical_detail"), novelty_note=o.get("novelty_note"),
                confidence=o.get("confidence"), data_limitations=o.get("data_limitations") or [], coverage_gaps=gaps,
                themes=d.get("themes") or [], features=features, tier=d["tier"], tier_rationale=d["tier_rationale"],
                score_version=d["score_version"], order_key=d["order_key"], status="verified",
                revision=rev, supersedes_id=sup, change_kind=kind, available_at=story.available_at or ctx.clock.as_of,
                run_id=ctx.run_id)
            db.add(ins)
            db.flush()
            db.merge(WhyFlagged(insight_id=ins.id, features=d["features"], gates=d["trace"]["gates"],
                                materiality=d["trace"]["materiality"], routing={},
                                exposure_path=(d["exposure_paths"] or [None])[0], score_version=d["score_version"]))
            story.status = "insight"
            ledger_append(db, ins, "created" if rev == 1 else "revised", prompt_keys=[d.get("prompt_ref") or ""])
            revise.record_correction(db, ins, note=o.get("novelty_note") or kind,
                                     detail={"trigger": "reader", "material": material or []})
            ids.append(ins.id)
        # retractions written by verify in this run (a later verification failed) are routed as correction notices
        ids += [i for i in db.execute(select(Insight.id).where(Insight.run_id == ctx.run_id,
                                                               Insight.change_kind == "retraction")).scalars()
                if i not in ids]
    return ids


def _number_badges(db, d: dict) -> tuple[list[dict], list[dict]]:
    """H16: label each number in the claim and in every citation ``quoted`` / ``computed`` / ``review``."""
    from services.verify.badges import badges

    quotes = [(f["ev"][0] if f.get("ev") else None, f["quote"]) for f in d.get("facts") or [] if f.get("verbatim")]
    computed: list = [v for k, v in (d.get("features") or {}).items() if isinstance(v, (int, float))
                      and not isinstance(v, bool) and k not in ("corroboration",)]
    computed += [p.get("fund_weight") * 100 for p in d.get("exposure_paths") or [] if p.get("fund_weight")]
    if d.get("forecast"):
        computed.append(d["forecast"].get("p"))
    cits = [{**c, "numbers": badges(c.get("text", ""), quotes=quotes, computed=computed)} for c in d["citations"]]
    claim = [{**b, "where": "claim"} for b in badges(d["claim"], quotes=quotes, computed=computed)]
    return cits, claim


@step("insights.route", config_deps=("rules/routing", "alert_rule/*"), input="list[insight_id]",
      output="list[dict]")
async def route(ctx: StepContext, insight_ids: list[str]) -> list[dict]:
    """ZEN routing per audience → one-way risk table (code + ``risk_reviewer``, downgrade only) → shrink-only clamps
    (24 h dup, daily cap, quiet hours on the clock's as_of). Every clamp writes a suppression row."""
    if semantic.enabled(ctx):
        return await semantic.route(ctx, insight_ids if insight_ids is not None else ctx.params.get("insight_ids", []))
    from services.insights import risk as risk_mod

    routing = _rules(ctx, "routing")
    from services.workspaces.runtime import resolved_settings
    with ctx.session() as db:
        audiences = [a["id"] for a in resolved_settings(db)["audiences"]]
    caps = {r.body["audience"]: r.body.get("max_per_day", 8) for r in ctx.view.list("alert_rule")}
    quiet = {r.body["audience"]: r.body.get("quiet_hours") for r in ctx.view.list("alert_rule") if r.body.get("quiet_hours")}
    urgent = set(ctx.params.get("urgent_types", ["talent_move", "compute_deal", "financing", "safety_event"]))
    use_agent = bool(ctx.params.get("risk_reviewer", True))
    budget = float(ctx.params.get("agent_budget_usd", 2.0))
    decisions = []
    for iid in insight_ids or []:
        with ctx.session() as db:
            ins = db.get(Insight, iid)
            f = ins.features or {}
            inputs = {**f, "tier": ins.tier, "type": ins.type, "exposure": f.get("exposure"),
                      "person_tier": f.get("person_tier"), "change_kind": ins.change_kind}
            pre = [a for a in audiences if (rules_mod.evaluate(routing, {**inputs, "audience": a}).first
                                            .get("decision") or "suppress") == "alert"]
            notice: set[str] = set()
            if ins.change_kind in ("correction", "retraction") and ins.supersedes_id:
                prior = select(Insight.id).where(Insight.story_id == ins.story_id, Insight.id != ins.id)
                notice = set(db.execute(select(Alert.audience).where(Alert.insight_id.in_(prior),
                                                                     Alert.status == "sent")).scalars())
        rk = await risk_mod.review(ins, pre, use_agent=use_agent and bool(pre), run_id=ctx.run_id, clock=ctx.clock,
                                   budget_usd=budget, view=ctx.view)
        with ctx.session() as db:
            routed = route_decisions(db, routing_rules=routing, insight_inputs=inputs, story_id=ins.story_id, namespace=ctx.namespace,
                                     audiences=audiences, at=ctx.clock.as_of, caps=caps, quiet=quiet,
                                     urgent_types=urgent, risk=rk.decisions, risk_reasons=rk.reasons,
                                     notice_audiences=notice)
            wf = db.get(WhyFlagged, iid)
            if wf is not None:
                wf.routing = {r.audience: {"decision": r.decision, "rule": r.rule, "clamps": r.clamps,
                                           "risk": {"source": rk.source, "max": rk.decisions.get(r.audience),
                                                    "agent": rk.agent_reason}} for r in routed}
            for r in routed:
                for c in r.clamps:
                    suppress.log(db, unit_kind="alert", unit_id=iid, step=ctx.step_id, rule=c["rule"],
                                 reason=f"{c.get('from', 'alert')} → {c.get('to', 'held')}",
                                 detail={**c, "risk_source": rk.source} if c["rule"] == "risk_downgrade" else c,
                                 audience=r.audience, run_id=ctx.run_id)
                if r.decision == "suppress":
                    suppress.log(db, unit_kind="insight", unit_id=iid, step=ctx.step_id, rule=f"routing:{r.rule}",
                                 reason="below the audience's bar", audience=r.audience, run_id=ctx.run_id)
                decisions.append({"insight_id": iid, "audience": r.audience, "decision": r.decision, "rule": r.rule,
                                  "hold_until": r.hold_until.isoformat() if r.hold_until else None})
    # Second-order implications: enqueue exposure_analyst research for critical/high insights with an exposure path
    # or thesis impact. Research only: it never changes the routing decisions above.
    from services.insights import implications
    try:
        ctx.notes["implications"] = await implications.enqueue(ctx, insight_ids or [])
    except Exception as exc:  # noqa: BLE001 - optional follow-up research never fails routing
        ctx.notes["implications"] = {"error": f"{type(exc).__name__}: {exc}"[:300], "enqueued": []}
    return decisions


@step("insights.alert", input="list[dict]", output="list[alert_id]")
async def alert(ctx: StepContext, decisions: list[dict]) -> list[str]:
    """``alert_writer`` over the prefetched evidence pack with T1–T4 on its output; code renderer on any failure.
    Questions to ask (I9) on PM alerts; follow-ups opened from falsifiers (with content keywords)."""
    from services.insights import alert_writer
    from services.insights.followups import keywords
    from services.kg.queries import exposure_tickers
    from services.workflow.clock import parse_dt

    if ctx.clock.mode == "retrospective" and semantic.enabled(ctx):
        from services.verify.gate import require_publishable
        from services.verify.ledger import insight_payload
        receipt_ids = []
        with ctx.session() as db:
            for decision in decisions or []:
                if decision.get("decision") != "alert":
                    continue
                ins = db.get(Insight, decision["insight_id"])
                from services.insights.recovery import reuse_for
                reused = (reuse_for(db, ins, ctx.run_id, ctx.clock, ctx.namespace)
                          if ins is not None and ins.run_id != ctx.run_id else None)
                if ins is None or ins.namespace != ctx.namespace or (ins.run_id != ctx.run_id and reused is None):
                    raise DataError("Retrospective alert finding requires current-run or exact reuse provenance")
                require_publishable(db, ins, as_of=ctx.clock.as_of)
                selection = ((ins.features or {}).get("audience_selection") or {}).get(decision["audience"], {})
                if selection.get("decision") != "alert" or (selection.get("call") or {}).get("run_id") != ctx.run_id:
                    raise DataError("Retrospective alert requires the stored model selection")
                row = suppress.log(db, unit_kind="alert", unit_id=ins.id, step=ctx.step_id,
                    rule="delivery:retrospective", reason="Retrospective research never delivers a current alert",
                    detail={"version": "retrospective-delivery/v1", "delivery": "suppressed_retrospective",
                        "namespace": ctx.namespace, "clock": ctx.clock.to_dict(), "revision": ins.revision,
                        "payload_digest": sha256(insight_payload(ins)), "selection_digest": sha256(selection)},
                    audience=decision["audience"], run_id=ctx.run_id)
                receipt_ids.append(row.id)
        ctx.notes["retrospective_delivery"] = {"status": "suppressed_retrospective", "receipt_ids": receipt_ids}
        return []

    use_writer = bool(ctx.params.get("alert_writer", True))
    budget = float(ctx.params.get("agent_budget_usd", 2.0))
    ids = []
    with ctx.session() as db:
        allowed = exposure_tickers(db, ctx.clock.as_of)
    for d in decisions or []:
        if d["decision"] != "alert":
            continue
        with ctx.session() as db:
            ins = db.get(Insight, d["insight_id"])
            evs = evidence.get_many(db, ins.evidence_ids)
            db.expunge_all()
        if ins.change_kind == "retraction":
            w = {"title": f"[retraction] {ins.claim}"[:300], "writer": "code", "fallback": "retraction", "questions": [],
                 "body": f"**Retracted.** {ins.tier_rationale or ''}\n\nThe earlier alert on this story no longer stands."}
        else:
            w = await alert_writer.write(ins, d["audience"], evs, as_of=ctx.clock.as_of, allowed_tickers=allowed,
                                         use_writer=use_writer, run_id=ctx.run_id, clock=ctx.clock,
                                         budget_usd=budget, ref=ctx.ref(unit=ins.id), view=ctx.view)
        if semantic.enabled(ctx) and w["writer"] == "code" and ins.change_kind != "retraction":
            semantic.pending(ctx, ins.id, "alert writer unavailable or unsupported output")
            continue
        with ctx.session() as db:
            ins = db.get(Insight, d["insight_id"])
            if w["writer"] == "code" and w.get("fallback") not in (None, "writer_off", "retraction"):
                suppress.log(db, unit_kind="alert", unit_id=ins.id, step=ctx.step_id,
                             rule=f"alert_writer_fallback:{w['fallback'].split(':')[0]}",
                             reason="alert_writer output not used; code renderer shipped",
                             detail={"problems": w.get("problems", [])}, audience=d["audience"], run_id=ctx.run_id)
            hold = parse_dt(d.get("hold_until"))
            a = Alert(namespace=ctx.namespace, id=new_id("alr"), insight_id=ins.id, story_id=ins.story_id, audience=d["audience"],
                      rule=d["rule"], title=w["title"], body=w["body"],
                      action={**alert_render.action_block(ins, d["audience"], presentation=alert_render.audience_presentation(db, d["audience"])),
                              "questions": w["questions"], "verification": w.get("verification"), "body_digest": sha256(w["body"]), "title_digest": sha256(w["title"])}, writer=w["writer"],
                      status="held" if hold else "pending", hold_until=hold, as_of=ctx.clock.as_of)
            db.add(a)
            ids.append(a.id)
            follow_up_requested = (not semantic.enabled(ctx) or bool(((ins.features or {}).get("research_decision") or {}).get("investigation_required")))
            if follow_up_requested and ins.falsifier and not db.execute(select(FollowUp).where(FollowUp.insight_id == ins.id,
                                                                       FollowUp.kind == "falsifier")).first():
                db.add(FollowUp(id=new_id("fu"), insight_id=ins.id, kind="falsifier", text=ins.falsifier,
                                entities=ins.entities, due_at=ctx.clock.as_of + timedelta(days=30),
                                rule=({"decision_owner": "model", "question": ins.falsifier} if semantic.enabled(ctx) else
                                      {"entities": ins.entities, "types": [ins.type], "keywords": keywords(ins.falsifier)})))
            ctx.notes[f"writer_{w['writer']}"] = ctx.notes.get(f"writer_{w['writer']}", 0) + 1
    return ids


@step("insights.send", input="list[alert_id]", output="dict")
def send(ctx: StepContext, alert_ids: list[str]) -> dict:
    """Idempotent send (alert_sends ledger) to the Inbox and the audience's channels (``alert_rule.channels``:
    Apprise email / Slack, signed webhook); freezes what was sent; publishes the insight."""
    from infra.notifications import notify
    from services.delivery.outbox import enqueue
    from services.verify.gate import require_publishable
    from services.workflow.ledgers import claim_alert

    channels = {r.body["audience"]: list(r.body.get("channels") or ["inbox"]) for r in ctx.view.list("alert_rule")}
    sent = skipped = held = 0
    period = ctx.clock.as_of.date().isoformat()
    with ctx.session() as db:
        from db.workflow_privacy import workflow_is_private
        if workflow_is_private(db, ctx.run_id):
            # Private research may produce candidate alerts for its owner, but
            # cannot publish/send them through the scheduled monitoring path.
            ctx.notes["publication"] = "private research requires explicit selected-insight publication"
            return {"sent": 0, "skipped": len(alert_ids or []), "held": 0, "private": True}
        due = list(db.execute(select(Alert).where(Alert.id.in_(alert_ids or []))).scalars())
        due += list(db.execute(select(Alert).where(Alert.status == "held", Alert.namespace == ctx.namespace, Alert.hold_until <= ctx.clock.as_of)).scalars())
        for a in {x.id: x for x in due}.values():
            if a.status == "held" and a.hold_until and a.hold_until > ctx.clock.as_of:
                held += 1
                continue
            if a.namespace != ctx.namespace:
                raise ValueError("alert namespace mismatch")
            ins = db.get(Insight, a.insight_id)
            if a.writer == "alert_writer":
                from db.data_models import Evidence
                proof_value = (a.action or {}).get("verification") or {}
                proof = db.get(Evidence, proof_value.get("authority_evidence_id")) if proof_value.get("authority_evidence_id") else None
                expected = {key: value for key, value in proof_value.items() if key != "authority_evidence_id"}
                if (proof is None or proof.producer != "code:alert-verification/v1" or proof.value != expected
                        or expected.get("body_digest") != sha256(a.body) or expected.get("title_digest") != sha256(a.title)
                        or expected.get("audience") != a.audience
                        or expected.get("questions_digest") != sha256((a.action or {}).get("questions", []))):
                    a.status = "blocked"
                    skipped += 1
                    continue
            require_publishable(db, ins, as_of=ctx.clock.as_of)
            if not claim_alert(db, story_id=a.story_id, audience=a.audience, rule=a.rule, period=period,
                               insight_id=a.insight_id, namespace=ctx.namespace, revision=ins.revision):
                # A retry must not rewrite the state of an alert already delivered.
                if a.status != "sent":
                    a.status = "suppressed"
                skipped += 1
                continue
            if not ctx.clock.is_replay:
                notify(a.title, a.body, kind="alert", severity="warning", audience=a.audience,
                       data={"insight_id": a.insight_id, "alert_id": a.id, "action": a.action},
                       source_kind="workflow", source_ref=ctx.workflow, run_id=ctx.run_id, dedupe_key=f"alert:{a.id}",
                       db=db)
            chans = ["inbox"] if ctx.params.get("inbox_only") else channels.get(a.audience, ["inbox"])
            external = {}
            for channel in dict.fromkeys(chans):
                if channel == "inbox":
                    continue
                key = enqueue(db, namespace=ctx.namespace, insight_id=ins.id, revision=ins.revision,
                              audience=a.audience, channel=channel, title=a.title, body=a.body,
                              data={"insight_id": ins.id, "alert_id": a.id, "rule": a.rule, "action": a.action},
                              alert_id=a.id)
                external[channel] = "pending" if key else "skipped_replay"
            a.delivery = {"inbox": "skipped_replay" if ctx.clock.is_replay else "sent", **external}
            a.status, a.sent_at = "sent", ctx.clock.as_of
            ins = db.get(Insight, a.insight_id)
            freeze_alert(db, alert_id=a.id, insight_id=a.insight_id, audience=a.audience, body=a.body,
                         forecast=ins.forecast)
            if ins.status not in ("published", "retracted"):
                ins.status, ins.published_at = "published", ctx.clock.as_of
                ledger_append(db, ins, "published")
            sent += 1
    return {"sent": sent, "duplicates": skipped, "held": held}


@step("insights.decision_log", input="dict", output="dict")
def decision_log(ctx: StepContext, _: Any) -> dict:
    """Freeze forecasts of insights published in this run (hash-chained). Settlement is M8's outcome loop."""
    from services.features.prices import day0

    if ctx.clock.is_replay:
        return {"frozen": 0, "sink": "replay"}
    n = duplicates = 0
    with ctx.session() as db:
        rows = db.execute(select(Insight).where(Insight.run_id == ctx.run_id, Insight.status == "published",
                                                Insight.forecast.is_not(None))).scalars().all()
        for ins in rows:
            fc = ins.forecast
            if (ins.field_status or {}).get("forecast") == "blocked":
                continue
            from datetime import datetime, timezone
            if fc.get('probability_event'):
                start = forward_anchor(now())
                anchor = 'first_retained_session_on_or_after_anchor'
            else:
                t0 = day0(db, fc['ticker'], ins.available_at)
                start = datetime.combine(t0, datetime.min.time(), tzinfo=timezone.utc) if t0 else ins.available_at
                anchor = 'explicit_session_date'
            capture = freeze_forecast(db, insight_id=ins.id, t0=start, insight_type=ins.type, ticker=fc["ticker"],
                            direction=fc["direction"], p=fc.get("p"), horizon_days=fc.get("horizon_days"),
                            probability_event=fc.get('probability_event'), session_anchor=anchor,
                            capture_key=sha256(['single', ins.id, ins.revision]))
            if capture.id in db.info.get('frozen_forecast_created_ids', set()):
                n += 1
            else:
                duplicates += 1
    return {"frozen": n, 'duplicates': duplicates}


# ---------------------------------------------------------------------------
# M4: T3 cross-family judge (on flags only) and T4 publish gate per field
# ---------------------------------------------------------------------------


@step("insights.judge", kind="llm", profile="judge_a", input="list[draft]", output="list[draft]")
async def judge_t3(ctx: StepContext, drafts: list[dict]) -> list[dict]:
    """T3 on flagged drafts: typed issues → one revision → re-judge → drop with a suppression row if still failing."""
    if semantic.enabled(ctx):
        return await semantic.judge(ctx, drafts)
    from db.llm_models import LLMCall
    from services.llm.result_identity import parsed_digest
    from services.verify import judge as t3
    from services.verify.provenance import model_for_call
    out = []
    for d in drafts or []:
        if not t3.needs_judge(d):
            out.append(d)
            continue
        with ctx.session() as db:
            model = model_for_call(db, d.get("reader_call_id"), run_id=d.get("reader_run_id"))
            observed = db.get(LLMCall, d.get("reader_call_id")) if model else None
            if observed is None or observed.parsed_digest != parsed_digest(d.get("output")) or model != d.get("reader_model"):
                suppress.log(db, unit_kind="story", unit_id=d["story_id"], step=ctx.step_id,
                    rule="t3_writer_identity_unavailable", reason="original reader observation unavailable", run_id=ctx.run_id)
                continue
        ok_claims = [c for c in d["citations"] if c["status"] == "ok"]
        claims = [d["claim"], *[c["text"] for c in ok_claims]]
        quotes = [c.get("quote") or "" for c in ok_claims]
        groups = [quotes, *[[c.get("quote") or ""] for c in ok_claims]]
        ref = ctx.ref(unit=d["story_id"])
        verdict = await t3.judge(claims, [], ref=ref, view=ctx.view, writer_models=[model], claim_evidence=groups)
        if isinstance(verdict, Abstain):
            with ctx.session() as db:
                suppress.log(db, unit_kind="story", unit_id=d["story_id"], step=ctx.step_id,
                    rule="t3_unavailable", reason=verdict.reason, run_id=ctx.run_id)
            continue
        if verdict.issues:
            rev = await t3.revise_claim(d["claim"], verdict.issues, quotes, ref=ref, view=ctx.view)
            if not isinstance(rev, Abstain) and not any(issue.claim_index > 0 for issue in verdict.issues):
                checks = t2_numbers.check_text(rev.claim, quotes)
                valid = (bool(rev.claim.strip()) and not any(item.verdict != "pass" for item in checks)
                    and not t2_dates.invalid_dates(rev.claim) and not t2_dates.future_dates(rev.claim, ctx.clock.as_of))
                if valid:
                    second = await t3.judge([rev.claim, *claims[1:]], [], ref=ref, view=ctx.view,
                        writer_models=[model, rev._writer_model], claim_evidence=groups)
                    if not isinstance(second, Abstain) and not second.issues:
                        d["claim"] = rev.claim
                        d["judge"] = {"issues": [], "revised": True, "judge_model": second._judge_model,
                                      "judge_call_id": second._judge_call_id}
                        out.append(d)
                        continue
            with ctx.session() as db:
                suppress.log(db, unit_kind="story", unit_id=d["story_id"], step=ctx.step_id,
                    rule=f"t3_{verdict.issues[0].type}", reason=verdict.issues[0].note or verdict.issues[0].type,
                    detail={"issues": [i.model_dump() for i in verdict.issues]}, run_id=ctx.run_id)
            continue
        d["judge"] = {"issues": [], "revised": False, "judge_model": verdict._judge_model,
                      "judge_call_id": verdict._judge_call_id}
        out.append(d)
    ctx.notes["judged"] = sum(1 for d in drafts or [] if "judge" in d)
    return out


@step("insights.publish_gate", input="list[insight_id]", output="list[insight_id]")
def publish_gate(ctx: StepContext, insight_ids: list[str]) -> list[str]:
    """T4 per field: publishable | caveated | blocked. A blocked forecast still ships the event."""
    from sqlalchemy import func

    from db.data_models import PriceBar
    from db.insight_models import DecisionLog
    from services.kg.queries import exposure_tickers
    from services.verify.gate import apply, gate

    pack = _pack_cfg(ctx)
    thesis_ids = {r.body["id"] for r in ctx.view.list("thesis")}
    with ctx.session() as db:
        allowed = exposure_tickers(db, ctx.clock.as_of)
        settled = db.execute(select(func.count()).select_from(DecisionLog).where(DecisionLog.settled_at.is_not(None))
                             ).scalar_one()
        for iid in insight_ids or []:
            ins = db.get(Insight, iid)
            if semantic.enabled(ctx) and ins.run_id != ctx.run_id:
                from services.insights.recovery import reuse_for
                if reuse_for(db, ins, ctx.run_id, ctx.clock, ctx.namespace) is None:
                    raise DataError("Existing finding lacks exact current recovery proof")
                # Already published payload remains unchanged; current support and
                # assessment live in its recovery receipt and feed fresh routing.
                continue
            if ins.change_kind == "retraction":
                continue  # nothing to gate: the retraction notice ships as written by code
            panel = bool(ins.forecast) and db.execute(select(func.count()).select_from(PriceBar).where(
                PriceBar.ticker == ins.forecast["ticker"].upper())).scalar_one() > 0
            if ins.forecast and not panel and ctx.params.get("allow_forecast_without_panel"):
                panel = True
            status = gate(ins, has_price_panel=panel, allowed_tickers=allowed, thesis_ids=thesis_ids,
                          settled_forecasts=settled, show_p_before_settled=bool(pack.get("show_p_before_settled")),
                          review_numbers=(ins.features or {}).get("review_numbers"))
            if semantic.enabled(ctx):
                support = (ins.features or {}).get("support_review") or {}
                decision = (ins.features or {}).get("research_decision") or {}
                verdict = support.get("verdict") or decision.get("evidence_support")
                if verdict not in ("supported", "qualified"):
                    ins.status = "draft"
                    ins.field_status = {"claim": "blocked", "reason": "model support review pending"}
                    ctx.notes.setdefault("pending", []).append({"unit": iid, "reason": "model support review pending"})
                    continue
                status["claim"] = "caveated" if verdict == "qualified" else "publishable"
                status["audience_takes"] = status["claim"]
            blocked = [k for k, v in status.items() if v == "blocked"]
            apply(ins, status)
            ins.field_status = {**ins.field_status, "numbers": (ins.features or {}).get("number_badges") or []}
            for k in blocked:
                suppress.log(db, unit_kind="insight", unit_id=iid, step=ctx.step_id, rule=f"t4_blocked_{k}",
                             reason=f"{k} blocked by the publish gate; the event still ships", run_id=ctx.run_id)
            ledger_append(db, ins, "gated")
        if semantic.enabled(ctx):
            return [iid for iid in insight_ids or [] if (row := db.get(Insight, iid)) is not None
                    and row.status in ("verified", "caveated", "published", "retracted")]
    return insight_ids
