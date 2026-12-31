"""Workflow steps for plane-6 products: post-insight hooks, notes, book/thesis reviews and the deep-dive memo.

Deep dive (preset ``deep_dive``): scope (code; refuse if no scored context) → analysts (fan-out, ≤ 3, agents) →
debate (bull/bear, shadow) → memo (memo_writer + grader loop ≤ 2) → publish (product row; optional HITL).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from db.insight_models import Insight, Product
from db.types import new_id
from services.workflow.step import DataError, StepContext, step

ANALYSTS = ["exposure_analyst", "fundamentals_analyst", "market_analyst", "thesis_analyst", "frontier_analyst"]


@step("insights.post", input="list[insight_id]", output="list[insight_id]")
async def post(ctx: StepContext, insight_ids: list[str]) -> list[str]:
    """After the publish gate: follow-up resolution, per-type signal hooks (``signals.on_insight``: KPIs, contract
    ledger, benchmarks, experiment cards, watches), and the bull/bear review in SHADOW
    on code-gated triggers (critical/high with a forecast, contested, held > 5 % NAV). Shadow never changes tiers."""
    import logging

    from services.insights import semantic
    if semantic.enabled(ctx):
        ctx.notes["decision_owner"] = "model analysis; legacy keyword follow-up and categorical debate triggers bypassed"
        return insight_ids
    from services.insights import agent_call, debate, followups
    from services.insights.products import signals

    triggers: list[tuple[str, str]] = []
    resolved = 0
    with ctx.session() as db:
        for iid in insight_ids or []:
            ins = db.get(Insight, iid)
            # falsifier → refuted / catalyst, watch → confirmed first; on_insight's watch matching sees what is left
            if not ctx.clock.is_replay:
                resolved += len(followups.match(db, ins))
                signals.on_insight(db, ins)
            t = debate.trigger_for(ins)
            if t and ctx.params.get("debate", True) and ins.change_kind != "retraction":
                triggers.append((iid, t))
    ran, failed = 0, 0
    budget = float(ctx.params.get("debate_budget_usd", 2.0))
    for iid, t in triggers[: int(ctx.params.get("max_debates", 3))]:
        if agent_call.run_spent(ctx.run_id) >= budget:
            ctx.notes["debate_skipped"] = "budget"
            break
        try:
            agent_call.release_view(ctx.view)
            await debate.review(iid, trigger=t, run_id=ctx.run_id, shadow=True)
            ran += 1
        except Exception as exc:  # noqa: BLE001 - shadow measurement must never fail the pipeline
            failed += 1
            logging.getLogger(__name__).info("shadow debate failed for %s: %s", iid, exc)
    ctx.notes.update({"debate_triggers": len(triggers), "debates": ran, "debate_failed": failed,
                      "follow_ups_resolved": resolved})
    return insight_ids


@step("products.note", kind="agent", input="None", output="dict")
async def note(ctx: StepContext, _: Any) -> dict:
    """Morning note / digest for one audience over the clock window."""
    from services.insights import semantic
    if semantic.enabled(ctx):
        from services.insights.digests import build_digest
        return await build_digest(audience=ctx.params.get("audience", "investment"), as_of=ctx.clock.as_of,
            days=int(ctx.params.get("days", ctx.clock.window_days)), language=ctx.params.get("language", "en"),
            run_id=ctx.run_id, digest_key=ctx.params.get("digest_key") or f"{ctx.params.get('audience', 'investment')}_morning",
            budget_usd=float(ctx.params.get("agent_budget_usd", 1.0)), view=ctx.view, context=ctx)
    from services.insights.products.note import build

    return await build(audience=ctx.params.get("audience", "investment"), as_of=ctx.clock.as_of,
                       days=int(ctx.params.get("days", ctx.clock.window_days)), language=ctx.params.get("language", "en"),
                       run_id=ctx.run_id, digest_key=ctx.params.get("digest_key"))


@step("products.digest", kind="agent", input="None", output="dict")
async def digest(ctx: StepContext, _: Any) -> dict:
    """Weekly digest for one audience (``language: de`` renders the German PM note); code digest as the fallback."""
    from services.insights.digests import build_digest

    return await build_digest(audience=ctx.params.get("audience", "investment"), as_of=ctx.clock.as_of,
                              days=int(ctx.params.get("days", ctx.clock.window_days or 7)),
                              language=ctx.params.get("language", "en"), run_id=ctx.run_id,
                              digest_key=ctx.params.get("digest_key"), use_writer=bool(ctx.params.get("writer", True)),
                              budget_usd=float(ctx.params.get("agent_budget_usd", 1.0)), view=ctx.view, context=ctx)


BOOK_SECTIONS = ["Attribution", "Exposure moves", "What drove it"]


def _hhi(weights: dict[str, float]) -> float:
    tot = sum(weights.values()) or 1.0
    return round(sum((w / tot) ** 2 for w in weights.values()), 4)


def book_moves(db, as_of, days: int, fund_id: str | None = None) -> dict[str, Any]:
    """Exposure and factor moves computed by code: theme weights now vs ``days`` ago and their deltas, position
    weight changes, and concentration (HHI) before / after."""
    from services.features import operators as op
    from services.kg.queries import positions, theses_for_ticker

    def snap(at):
        pos = positions(db, fund=fund_id, as_of=at)
        w = {p["ticker"]: float(p.get("weight") or 0.0) for p in pos}
        themes = {t: [x.split(":", 1)[1] for x in theses_for_ticker(db, t, at)] or ["unmapped"] for t in w}
        return w, op.exposure_by_theme(w, themes)

    w0, th0 = snap(as_of - timedelta(days=days))
    w1, th1 = snap(as_of)
    themes = {k: {"before": th0.get(k, 0.0), "now": th1.get(k, 0.0), "delta": round(th1.get(k, 0.0) - th0.get(k, 0.0), 4)}
              for k in sorted(set(th0) | set(th1))}
    pos = {t: {"before": w0.get(t, 0.0), "now": w1.get(t, 0.0), "delta": round(w1.get(t, 0.0) - w0.get(t, 0.0), 4)}
           for t in sorted(set(w0) | set(w1))}
    return {"themes": themes, "positions": {k: v for k, v in pos.items() if v["delta"]},
            "added": sorted(set(w1) - set(w0)), "removed": sorted(set(w0) - set(w1)),
            "concentration_hhi": {"before": _hhi(w0), "now": _hhi(w1)}}


def weight_values(moves: dict) -> list[dict]:
    """Theme and position weights are fractions; the review prints them as percentages, so the number check gets them
    typed as fractions (0.09 → 9.0 %) rather than as bare counts."""
    return [{"value": float(v[k]), "unit": "fraction"} for group in ("themes", "positions")
            for v in (moves.get(group) or {}).values() for k in ("before", "now", "delta")
            if isinstance(v.get(k), (int, float)) and not isinstance(v.get(k), bool)]


def book_insights(db, as_of, days: int, held: set[str], k: int = 12) -> list[Insight]:
    """Insights of the period that touch a held name (replaces the empty-query search: selection is by code)."""
    rank = {"critical": 0, "high": 1, "medium": 2}
    rows = db.execute(select(Insight).where(Insight.available_at > as_of - timedelta(days=days),
                                            Insight.available_at <= as_of, Insight.tier.in_(tuple(rank)),
                                            Insight.status.in_(("verified", "caveated", "published")))).scalars().all()
    rows = [i for i in rows if any(p.get("ticker") in held for p in i.exposure_paths or [])] or list(rows)
    return sorted(rows, key=lambda i: (rank.get(i.tier, 9), -(i.order_key or [0])[0]))[:k]


def book_code_body(attr: dict, moves: dict, cards: list[dict], ev: dict[str, str]) -> str:
    contrib = list((attr.get("contributions") or {}).items())[:6]
    lines = ["# Attribution"]
    lines += [f"- {t}: {c * 100:+.2f}% contribution [{ev['attr']}]" for t, c in contrib] or \
        [f"No priced positions in the period [{ev['attr']}]."]
    lines += [f"- Known positions' snapshot contribution estimate {attr.get('book_return', 0) * 100:+.2f}% [{ev['attr']}]"]
    active = attr.get("active_return")
    lines += [f"- Covered-weight benchmark comparison {active * 100:+.2f}% [{ev['attr']}]" if active is not None
              else f"- Benchmark comparison unavailable [{ev['attr']}]"]
    lines += [f"- {limitation} [{ev['attr']}]" for limitation in attr.get("limitations", [])]
    lines.append("# Exposure moves")
    moved = [(k, v) for k, v in moves["themes"].items() if v["delta"]]
    lines += [f"- {k}: {v['before'] * 100:.1f}% → {v['now'] * 100:.1f}% [{ev['moves']}]" for k, v in moved] or \
        [f"- No theme exposure changed [{ev['moves']}]"]
    h = moves["concentration_hhi"]
    lines.append(f"- Concentration (HHI) {h['before']:.4f} → {h['now']:.4f} [{ev['moves']}]")
    lines.append("# What drove it")
    lines += [f"- {c['claim']} [{c['ev'][0]}]" for c in cards if c["ev"]][:6] or ["Nothing material touched the book."]
    return "\n".join(lines)


@step("products.book_review", kind="agent", input="None", output="dict")
async def book_review(ctx: StepContext, _: Any) -> dict:
    """Code computes attribution, exposure and factor moves and picks the insights touching held names; the writer
    explains; T1 strip, lint and footnotes by code; code-rendered review on any writer failure."""
    from services.agents_v2.policy import invoke
    from services.agents_v2.tools.base import ToolContext
    from services.auth.service import execution_principal
    from services.evidence import store as evidence
    from services.insights import agent_call
    from services.insights.product_checks import check, evidence_ids
    from services.kg.queries import positions

    days = int(ctx.params.get("period", 20))
    as_of = ctx.clock.as_of
    tctx = ToolContext(clock=ctx.clock, principal=execution_principal(), pack=ctx.view.pack,
                      run_id=ctx.run_id, surface="route", tier="analyst")
    from services.kg.queries import default_fund
    with ctx.session() as db:
        fund_id = ctx.params.get("fund_id") or default_fund(db)
    attr = await invoke("compute_book_attribution", {"period": days, "fund_id": fund_id}, tctx)
    with ctx.session() as db:
        moves = book_moves(db, as_of, days, fund_id=fund_id)
        mv_ev = evidence.put(db, kind="tool_result", value=moves, producer=f"step:{ctx.step_id}", run_id=ctx.run_id,
                             available_at=as_of, published_at=as_of, meta={"method": "theme weights now vs then"}).id
        held = {p["ticker"] for p in positions(db, fund=fund_id, as_of=as_of)}
        cards = [{"id": i.id, "claim": i.claim, "tier": i.tier, "ev": i.evidence_ids[:2],
                  "tickers": [p["ticker"] for p in i.exposure_paths if p.get("held")]}
                 for i in book_insights(db, as_of, days, held)]
    ev = {"attr": attr["ev_id"], "moves": mv_ev}
    pack = [ev["attr"], mv_ev, *sorted({e for c in cards for e in c["ev"]})]
    computed = [attr["data"], moves, *weight_values(moves)]
    writer, res = "code", None
    if ctx.params.get("writer", True):
        out, why = await agent_call.call(
            "memo_writer", f"Write the book review. Sections (# headings): {', '.join(BOOK_SECTIONS)}. Explain the "
            f"computed numbers; never compute new ones.\nAttribution [{ev['attr']}]: {attr['data']}\n"
            f"Exposure and factor moves [{mv_ev}]: {moves}\nInsights touching held names: {cards}\n"
            "Every bullet cites [ev-…].", evidence_pack=pack, clock=ctx.clock, parent_run=ctx.run_id,
            budget_usd=float(ctx.params.get("agent_budget_usd", 1.0)), view=ctx.view)
        if out is not None:
            with ctx.session() as db:
                res = await check(db, out["answer"], pack_ids=pack, required_sections=BOOK_SECTIONS,
                                  extra_values=computed, judge=True, writer_result=out, ref=ctx.ref(), view=ctx.view,
                                  footer="_Research, not investment advice._")
            writer = "memo_writer" if res["ok"] else "code"
    if writer == "code":
        with ctx.session() as db:
            res = await check(db, book_code_body(attr["data"], moves, cards, ev), pack_ids=pack,
                              required_sections=BOOK_SECTIONS, extra_values=computed, footer="_Research, not investment advice._")
    status = "published" if res["ok"] else "blocked"
    with ctx.session() as db:
        from services.kg.queries import default_fund
        p = Product(namespace=ctx.namespace, id=new_id("prd"), kind="book_review", key="book", audience="investment",
                    period=as_of.date().isoformat(), title=f"Book review {as_of.date()}",
                    body=res["body"],
                    sections={"attribution": attr["data"], "moves": moves, "insights": cards, "fund_id": fund_id},
                    evidence_ids=evidence_ids(pack, res), insight_ids=[c["id"] for c in cards], lint=res["lint"], verify=res["verify"],
                    status=status, run_id=ctx.run_id, writer=writer, published_at=as_of if status == "published" else None)
        db.add(p)
        pid = p.id
    return {"product_id": pid, "status": status, "writer": writer}


@step("products.thesis_review", input="None", output="dict")
def thesis_review(ctx: StepContext, _: Any) -> dict:
    """Pillar scorecard and update log per thesis, written by code from insight thesis impacts."""
    from services.insights.products.signals import store_product
    from services.kg.queries import thesis_state

    since = ctx.clock.as_of - timedelta(days=int(ctx.params.get("days", 30)))
    out = {}
    with ctx.session() as db:
        theses = [r.body["id"] for r in ctx.view.list("thesis")]
        rows = db.execute(select(Insight).where(Insight.available_at > since, Insight.available_at <= ctx.clock.as_of,
                                                Insight.status.in_(("verified", "caveated", "published")))).scalars().all()
        for t in theses:
            hits = [(i, x) for i in rows for x in i.thesis_impacts if x.get("thesis") == t]
            st = thesis_state(db, f"thesis:{t}", ctx.clock.as_of)
            card = {p["id"].split(":")[-1]: {"supports": 0, "challenges": 0, "text": p["text"]} for p in st["pillars"]}
            for _, x in hits:
                key = x.get("pillar") or next(iter(card), None)
                if key in card and x["impact"] in ("supports", "challenges"):
                    card[key][x["impact"]] += 1
            log = [{"at": i.available_at.date().isoformat(), "impact": x["impact"], "claim": i.claim, "ev": i.evidence_ids[:2]}
                   for i, x in sorted(hits, key=lambda h: h[0].available_at)]
            out[t] = {"title": st["title"], "pillars": card, "log": log}
    body = "\n\n".join(f"## {t}: {v['title']}\n" + "\n".join(
        f"- {pid}: +{c['supports']} / −{c['challenges']} — {c['text']}" for pid, c in v["pillars"].items()) for t, v in
        out.items())
    return {"product_id": store_product("thesis_review", "theses", f"Thesis review {ctx.clock.as_of.date()}", body, out,
                                        audience="investment", period=ctx.clock.as_of.date().isoformat())}


# ---- deep dive -------------------------------------------------------------------------------


@step("dd.scope", input="None", output="list[dict]")
def dd_scope(ctx: StepContext, _: Any) -> list[dict]:
    """Build analyst briefs from the insight or question; refuse when there is no scored context."""
    iid, question = ctx.params.get("insight_id"), ctx.params.get("question")
    with ctx.session() as db:
        ins = db.get(Insight, iid) if iid else None
        if ins is None and not question:
            raise DataError("deep dive needs an insight_id or a question")
        pack = list(ins.evidence_ids) if ins else []
        q = question or f"Assess: {ins.claim}"
    if not pack and not ctx.params.get("allow_empty_context"):
        raise DataError("no scored context for this question: refusing (scored contexts, refuse if empty)")
    picks = ctx.params.get("analysts") or ["exposure_analyst", "thesis_analyst", "frontier_analyst"]
    ctx.notes["pack"] = pack
    return [{"agent": a, "brief": q, "pack": pack, "insight_id": iid} for a in picks[:3]]


@step("dd.analyst", kind="agent", input="dict", output="dict")
async def dd_analyst(ctx: StepContext, task: dict) -> dict:
    from services.agents_v2.runner import run_agent
    from services.insights.agent_call import release_view

    release_view(ctx.view)
    res = await run_agent(task["agent"], task["brief"], evidence_pack=task["pack"], clock=ctx.clock, parent_run=ctx.run_id)
    return {"agent": task["agent"], "findings": res["answer"], "ev_ids": res["ev_ids"], "insight_id": task["insight_id"]}


@step("dd.debate", kind="agent", input="list[dict]", output="dict")
async def dd_debate(ctx: StepContext, findings: list[dict]) -> dict:
    from services.insights import debate

    iid = next((f["insight_id"] for f in findings or [] if f.get("insight_id")), None)
    if not iid:
        return {"findings": findings, "debate": None}
    from services.insights.agent_call import release_view

    release_view(ctx.view)
    return {"findings": findings, "debate": await debate.review(iid, trigger="deep_dive", run_id=ctx.run_id)}


MEMO_SECTIONS = ["Question", "Answer", "Evidence", "Bull vs bear", "Falsifiers", "What to watch"]


@step("dd.memo", kind="agent", input="dict", output="dict")
async def dd_memo(ctx: StepContext, inp: dict) -> dict:
    """memo_writer → T1 strip, lint (sections, ev per bullet, numbers in the pack), T3 judge, footnotes → product.
    Failing checks → ``blocked``; ``hitl_publish`` → ``draft`` until :func:`approve_memo`."""
    from services.agents_v2.runner import run_agent
    from services.insights.agent_call import release_view
    from services.insights.product_checks import check, evidence_ids

    pack = sorted({e for f in inp["findings"] for e in f["ev_ids"]} | set(ctx.notes.get("pack") or []))
    release_view(ctx.view)
    res = await run_agent("memo_writer", f"Write the deep-dive memo. Sections (# headings): {', '.join(MEMO_SECTIONS)}."
                          f"\nFindings: {inp['findings']}\nDebate: {inp['debate']}",
                          evidence_pack=pack, clock=ctx.clock, parent_run=ctx.run_id)
    with ctx.session() as db:
        chk = await check(db, res["answer"], pack_ids=pack, required_sections=MEMO_SECTIONS, judge=True,
                          ref=ctx.ref(unit=ctx.params.get("insight_id") or "question"), view=ctx.view, writer_result=res)
        if res.get("abstained"):
            reason = ("No cached research response is available. Live research is disabled in this preview."
                      if "cache_miss" in res["answer"] else "The memo writer could not produce a supported research response.")
            chk.update(ok=False, body=reason, lint={"ok": False, "problems": [reason], "bullets": 0})
        status = "blocked" if not chk["ok"] else "draft" if ctx.params.get("hitl_publish") else "published"
        p = Product(namespace=ctx.namespace, id=new_id("prd"), kind="memo", key=ctx.params.get("insight_id") or "question",
                    title=f"Deep dive: {(ctx.params.get('question') or ctx.params.get('insight_id'))}"[:200],
                    body=chk["body"], evidence_ids=evidence_ids(pack, chk), sections={"findings": inp["findings"], "debate": inp["debate"]},
                    insight_ids=[ctx.params["insight_id"]] if ctx.params.get("insight_id") else [],
                    lint=chk["lint"], verify=chk["verify"], status=status, run_id=ctx.run_id, writer="memo_writer",
                    published_at=ctx.clock.as_of if status == "published" else None)
        db.add(p)
        db.flush()
        return {"product_id": p.id, "status": p.status, "stopped": res.get("stopped"), "lint": chk["lint"]}


class ApprovalError(Exception):
    pass


def approve_memo(product_id: str, principal: Any) -> dict:
    """HITL publish of a deep-dive memo: an analyst (or above, not read-only) moves a ``draft`` that passed its
    checks to ``published``. Blocked memos cannot be approved; they need a new run."""
    from db.base import SessionLocal
    from db.types import now

    if principal is None or getattr(principal, "read_only", False) or not principal.at_least("analyst"):
        raise PermissionError("approving a memo needs the analyst role")
    with SessionLocal() as db:
        p = db.execute(select(Product).where(Product.id == product_id).with_for_update()).scalar_one_or_none()
        if p is None or p.kind != "memo":
            raise ApprovalError("memo not found")
        if p.status != "draft":
            raise ApprovalError(f"memo is {p.status}, only a draft can be approved")
        from db.types import sha256
        if not (p.lint or {}).get("ok"):
            raise ApprovalError("memo failed its checks")
        if (p.verify or {}).get("body_digest") != sha256(p.body):
            raise ApprovalError("memo content changed after verification")
        from services.insights.product_checks import require_written_verification
        try:
            require_written_verification(db, p)
        except ValueError as exc:
            raise ApprovalError(str(exc)) from exc
        p.status, p.published_at, p.approved_by = "published", now(), principal.user_id
        p.verify = {**(p.verify or {}), "approved_by": principal.user_id}
        db.commit()
        return {"product_id": p.id, "status": p.status, "approved_by": p.approved_by}


@step("products.revalidate_report", kind="llm", input="None", output="dict")
async def revalidate_report(ctx: StepContext, _: Any) -> dict:
    """Recheck exact retained structured writer bytes and create a new product, preserving the blocked original."""
    from services.insights.report_revalidation import revalidate
    return await revalidate(ctx, str(ctx.params.get("source_product_id") or ""))


@step("products.repair_report", kind="llm", input="None", output="dict")
async def repair_report(ctx: StepContext, _: Any) -> dict:
    """Model-repair only explicitly failed structured statements, then rerun every check."""
    from services.insights.report_revalidation import repair
    return await repair(ctx, str(ctx.params.get("source_product_id") or ""))
