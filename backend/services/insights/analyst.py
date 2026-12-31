"""Agentic analysis stage (``insights.analyse``): a tool-using analyst reads each active company's findings together.

The funnel before this is deliberately single-call (cheap, repeatable): each story becomes at most one finding on
its own. This stage asks the ``finding_analyst`` agent, with tools and a loop, what the findings mean together for
the fund. Per company it gets a dossier: the verified findings in the lookback window plus the stories the filters
set aside (triage ``routine``/``notable``, extracted-but-unused). It investigates with tools and proposes
``analyst_synthesis`` insights.

Code still decides what ships: every proposal must cite at least two evidence ids the agent actually saw, build on
at least one dossier finding and add evidence beyond a single finding, name only tickers on the exposure map, and
its tier is capped (``high`` needs a held ticker with a stated direction and two findings; never ``critical``).
A no-op in replay, cache-only and private runs, and within a per-run budget.
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select

from db.insight_models import Insight, Story
from db.types import sha256
from services.insights import suppress
from services.workflow.step import StepContext, step

logger = logging.getLogger(__name__)

AGENT = "finding_analyst"
TYPE = "analyst_synthesis"
VISIBLE = ("verified", "caveated", "published")
TIER_WEIGHT = {"critical": 5, "high": 3, "medium": 2, "low": 1}
ASIDE_LABELS = ("routine", "notable", "material")
DIRECTION = {"up": "long", "down": "short"}
DEFAULTS = {"analyst_max_entities": 4, "analyst_lookback_days": 14, "analyst_budget_usd": 1.0,
            "analyst_max_findings": 15, "analyst_max_aside": 20}


def _param(ctx: StepContext, key: str) -> Any:
    return ctx.params.get(key, DEFAULTS[key])


def blocked_reason(ctx: StepContext) -> str | None:
    from services.llm import gateway

    if ctx.params.get("analyst") is False:
        return "disabled"
    if ctx.clock.is_replay:
        return "replay"
    if gateway.mode() == "cache_only":
        return "cache_only"
    if ctx.private:
        return "private"
    return None


def findings_in(db, since, as_of) -> list[SimpleNamespace]:
    """Visible findings in the window, as plain snapshots (the agent runs outside this session)."""
    rows = db.scalars(select(Insight).where(
        Insight.status.in_(VISIBLE), Insight.type != TYPE, Insight.change_kind != "retraction",
        Insight.available_at > since, Insight.available_at <= as_of).order_by(Insight.available_at.desc()))
    return [SimpleNamespace(id=r.id, entities=list(r.entities or []), tier=r.tier, type=r.type, claim=r.claim,
                            available_at=r.available_at, exposure_paths=list(r.exposure_paths or []),
                            evidence_ids=list(r.evidence_ids or [])) for r in rows]


def set_aside(db, entity: str, since, as_of, limit: int) -> list[Story]:
    """Stories about the entity that did not become findings: triage kept-but-unextracted or labelled routine."""
    rows = db.scalars(select(Story).where(
        Story.entities.contains([entity]), Story.available_at > since, Story.available_at <= as_of,
        Story.status.in_(("open", "suppressed"))).order_by(Story.available_at.desc()).limit(limit * 3))
    return [s for s in rows if ((s.triage or {}).get("label") in ASIDE_LABELS)][:limit]


def pick_entities(findings: list[SimpleNamespace], *, triggers: set[str] | None, limit: int) -> list[tuple[str, list[SimpleNamespace]]]:
    """Entities with at least two findings (a single finding is already published as is), ranked by tier weight.
    With ``triggers`` (a live run's new findings), only entities those touch."""
    by: dict[str, list[SimpleNamespace]] = {}
    for ins in findings:
        for e in ins.entities or []:
            by.setdefault(e, []).append(ins)
    if triggers is not None:
        touched = {e for ins in findings if ins.id in triggers for e in ins.entities or []}
        by = {e: v for e, v in by.items() if e in touched}
    ranked = sorted(((e, v) for e, v in by.items() if len(v) >= 2),
                    key=lambda kv: (-sum(TIER_WEIGHT.get(i.tier, 0) for i in kv[1]), kv[0]))
    return ranked[:limit]


def dossier(db, entity: str, findings: list[SimpleNamespace], *, since, as_of, max_findings: int, max_aside: int
            ) -> dict[str, Any]:
    top = sorted(findings, key=lambda i: (-TIER_WEIGHT.get(i.tier, 0), -i.available_at.timestamp()))[:max_findings]
    aside = set_aside(db, entity, since, as_of, max_aside)
    return {
        "entity": entity, "window": {"from": since.date().isoformat(), "to": as_of.date().isoformat()},
        "findings": [{"id": i.id, "date": i.available_at.date().isoformat(), "tier": i.tier, "type": i.type,
                      "claim": i.claim, "tickers": sorted({p.get("ticker") for p in i.exposure_paths or []
                                                           if p.get("ticker")})[:6],
                      "evidence": list(i.evidence_ids or [])[:4]} for i in top],
        "set_aside_stories": [{"story_id": s.id, "date": s.available_at.date().isoformat() if s.available_at else None,
                               "title": (s.title or "")[:200], "filter_label": (s.triage or {}).get("label")}
                              for s in aside],
    }


MIN_TOOL_CALLS = 3
ASIDE_ORDER = {"material": 0, "notable": 1, "routine": 2}


def checklist(d: dict[str, Any], held: set[str]) -> list[str]:
    """Concrete first checks, built by code from the dossier, so the agent starts by investigating, not summarising."""
    e = d["entity"]
    tickers = sorted({t for f in d["findings"] for t in f["tickers"]}, key=lambda t: (t not in held, t))
    aside = sorted(d["set_aside_stories"], key=lambda s: (ASIDE_ORDER.get(s.get("filter_label"), 3), s["date"] or ""))
    out = [f'kg_exposure_path(from_entity="{e}") - which listed names it touches, held or not, and how']
    out += [f'insight_story(story_id="{s["story_id"]}") - set aside as {s["filter_label"]}: "{s["title"][:90]}"'
            for s in aside[:4]]
    if tickers:
        out.append(f"data_market_snapshot(tickers={json.dumps(tickers[:5])}) - did the market react?")
    out.append(f'kg_lab_timeline(lab_id="{e}", since="{d["window"]["from"]}") - trajectory and earlier findings')
    out.append(f'insight_search(query="<a theme the findings share>", entities=["{e}"]) - related findings elsewhere')
    return out


def brief(d: dict[str, Any], held: set[str] | None = None) -> str:
    steps = "\n".join(f"{n}. {c}" for n, c in enumerate(checklist(d, held or set()), 1))
    return (f"Dossier for {d['entity']} ({d['window']['from']} to {d['window']['to']}): "
            f"{len(d['findings'])} findings and {len(d['set_aside_stories'])} set-aside stories.\n"
            f"{json.dumps(d, default=str)}\n\n"
            f"Start with these checks (call the tools; follow up on what they show):\n{steps}\n\n"
            f"An answer with fewer than {MIN_TOOL_CALLS} tool calls is rejected. When done, answer with only the JSON "
            "object described in your instructions.")


NUDGE = ("You answered without investigating. Run at least four of the listed checks now (exposure paths, the "
         "set-aside stories, the market snapshot, the timeline), follow up on anything that connects, then answer "
         "with only the JSON object. Zero insights is fine if the checks show nothing, but say what they showed.")


def check(proposal: dict[str, Any], *, dossier_ids: set[str], pack_ev: dict[str, set[str]], seen_ev: set[str],
          allowed: set[str], held: dict[str, dict]) -> tuple[dict[str, Any] | None, str]:
    """Code gate for one proposal. Returns (normalised insight fields, '') or (None, reason)."""
    claim = " ".join(str(proposal.get("claim") or "").split())
    if len(claim) < 40:
        return None, "claim_too_short"
    based = [i for i in dict.fromkeys(proposal.get("based_on") or []) if i in dossier_ids]
    if not based:
        return None, "no_dossier_finding"
    ev = [e for e in dict.fromkeys(proposal.get("evidence") or []) if isinstance(e, str) and e in seen_ev]
    if len(ev) < 2:
        return None, "fewer_than_two_seen_citations"
    own = set().union(*(pack_ev.get(i, set()) for i in based))
    if len(based) < 2 and not (set(ev) - own):
        return None, "restates_one_finding"
    tickers, dropped = [], []
    for t in proposal.get("tickers") or []:
        sym = str((t or {}).get("ticker") or "").upper().strip()
        if not sym:
            continue
        if sym not in allowed:
            dropped.append(sym)
            continue
        h = held.get(sym)
        tickers.append({"ticker": sym, "direction": DIRECTION.get(str(t.get("direction")).lower(), "unknown"),
                        "note": str(t.get("mechanism") or "")[:300], "edge_type": "analyst",
                        "path": f"analyst: {sym}", "held": h is not None, "fund_weight": (h or {}).get("weight")})
    held_directed = any(t["held"] and t["direction"] != "unknown" for t in tickers)
    asked = str(proposal.get("priority") or "low").lower()
    tier = "high" if asked == "high" and held_directed and len(based) >= 2 else (
        "medium" if asked in ("high", "medium") else "low")
    try:
        conf = max(0.0, min(1.0, float(proposal.get("confidence"))))
    except (TypeError, ValueError):
        conf = None
    return {"claim": claim, "based_on": based, "evidence": ev, "tickers": tickers, "tier": tier,
            "asked_priority": asked, "confidence": conf, "dropped_tickers": dropped,
            "why": str(proposal.get("why_it_matters") or "")[:800], "watch": str(proposal.get("watch") or "")[:400],
            "caveats": [str(c)[:300] for c in (proposal.get("caveats") or [])][:4]}, ""


async def analyse_entity(ctx: StepContext, entity: str, findings: list[SimpleNamespace], *, since) -> dict[str, Any]:
    from services.insights import agent_call
    from services.insights.products._common import emit_insight, put_evidence
    from services.kg.queries import exposure_tickers, held_tickers

    as_of = ctx.clock.as_of
    with ctx.session() as db:
        d = dossier(db, entity, findings, since=since, as_of=as_of, max_findings=int(_param(ctx, "analyst_max_findings")),
                    max_aside=int(_param(ctx, "analyst_max_aside")))
    pack_ev = {f["id"]: set(f["evidence"]) for f in d["findings"]}
    evidence_pack = sorted(set().union(*pack_ev.values()))  # every id the dossier shows
    key = sha256([entity, sorted(pack_ev), [s["story_id"] for s in d["set_aside_stories"]]])[:16]
    record: dict[str, Any] = {"entity": entity, "findings": len(d["findings"]),
                              "set_aside": len(d["set_aside_stories"]), "dossier_key": key}
    with ctx.session() as db:
        done = db.scalar(select(Insight.id).where(Insight.type == TYPE,
                                                  Insight.features["dossier_key"].astext == key).limit(1))
    if done:
        return {**record, "skipped": "already_analysed"}
    with ctx.session() as db:
        held_now = set(held_tickers(db, as_of))
    res, why = await agent_call.call(AGENT, brief(d, held_now), evidence_pack=evidence_pack, clock=ctx.clock,
                                     parent_run=ctx.run_id, view=ctx.view)
    record["agent"] = why
    if res is None:
        return record
    calls, seen_ids = int(res.get("tool_calls") or 0), set(res.get("source_evidence_ids") or [])
    if calls < MIN_TOOL_CALLS:
        # One follow-up turn on the same thread: the agent keeps its context and is told to investigate.
        again, why2 = await agent_call.call(AGENT, NUDGE, clock=ctx.clock, parent_run=ctx.run_id, view=ctx.view,
                                            thread_id=res.get("thread_id"))
        record["nudged"] = why2
        if again is not None:
            calls = max(calls, int(again.get("tool_calls") or 0))  # the thread's count includes the first turn
            seen_ids |= set(again.get("source_evidence_ids") or [])
            res = {**again, "tool_calls": calls}
    if calls < MIN_TOOL_CALLS:
        record.update({"agent_run_id": res.get("run_id"), "tool_calls": calls, "skipped": "did_not_investigate"})
        return record
    out = agent_call.parse_json(res.get("answer") or "")
    if out is None:
        record["unparsed_answer"] = (res.get("answer") or "")[-1500:]
        out = {}
    res = {**res, "source_evidence_ids": sorted(seen_ids | set(res.get("source_evidence_ids") or []))}
    record.update({"agent_run_id": res.get("run_id"), "tool_calls": res.get("tool_calls"),
                   "plan_status": res.get("plan_status"), "plan_nudges": res.get("plan_nudges"),
                   "proposed": len(out.get("insights") or []), "no_insight_reason": out.get("no_insight_reason"),
                   "coverage_gaps": (out.get("coverage_gaps") or [])[:5]})
    seen = set(res.get("source_evidence_ids") or []) | set(evidence_pack)
    created, rejected = [], []
    with ctx.session() as db:
        allowed, held = exposure_tickers(db, as_of), held_tickers(db, as_of)
        for n, p in enumerate((out.get("insights") or [])[:3]):
            fields, reason = check(p if isinstance(p, dict) else {}, dossier_ids=set(pack_ev), pack_ev=pack_ev,
                                   seen_ev=seen, allowed=allowed, held=held)
            if fields is None:
                rejected.append(reason)
                suppress.log(db, unit_kind="dossier", unit_id=f"{entity}:{key}:{n}", step=ctx.step_id,
                             rule=f"analyst_{reason}", reason=reason, run_id=ctx.run_id,
                             detail={"claim": str((p or {}).get("claim") or "")[:400] if isinstance(p, dict) else None})
                continue
            self_ev = put_evidence(db, producer=f"agent:{AGENT}", available_at=as_of, inputs=fields["evidence"],
                                   value={"entity": entity, "agent_run_id": res.get("run_id"),
                                          "tool_calls": res.get("tool_calls"), "based_on": fields["based_on"],
                                          "why_it_matters": fields["why"], "watch": fields["watch"]})
            ents = list(dict.fromkeys([entity, *(e for i in findings if i.id in fields["based_on"]
                                                 for e in i.entities or [])]))[:8]
            ins, new = emit_insight(
                db, key=(entity, key, n), type=TYPE, claim=fields["claim"], entities=ents, available_at=as_of,
                evidence_ids=[self_ev, *fields["evidence"]], tier=fields["tier"], status="verified",
                exposure_paths=fields["tickers"], confidence=fields["confidence"], data_limitations=fields["caveats"],
                features={"producer": f"agent:{AGENT}", "dossier_key": key, "agent_run_id": res.get("run_id"),
                          "tool_calls": res.get("tool_calls"), "based_on": fields["based_on"],
                          "why_it_matters": fields["why"], "watch": fields["watch"],
                          "asked_priority": fields["asked_priority"], "dropped_tickers": fields["dropped_tickers"],
                          "source_tier": "analysis", "type_fields": {"entity": entity}})
            if new:
                ins.tier_rationale = (f"analyst agent proposed {fields['asked_priority']}; code tier {fields['tier']} "
                                      f"({len(fields['based_on'])} findings, "
                                      f"{'held ticker with a direction' if any(t['held'] and t['direction'] != 'unknown' for t in fields['tickers']) else 'no held ticker with a direction'})")
                ins.citations = [{"text": fields["claim"], "ev": fields["evidence"][:4], "status": "ok"}]
                # The card shows the mechanism and the next thing to watch (investment audience).
                ins.audience_takes = {"investment": {"what_it_means": fields["why"] or None,
                                                     "next_step": f"Watch: {fields['watch']}" if fields["watch"] else None}}
                created.append(ins.id)
    record.update({"created": created, "rejected": rejected})
    return record


@step("insights.analyse", kind="agent", input="list[insight_id]", output="list[insight_id]")
async def analyse(ctx: StepContext, insight_ids: Any) -> list[str]:
    """Pass-through of the incoming finding ids plus any ``analyst_synthesis`` insights the agent wrote. With no input
    (a standalone run) every entity with findings in the lookback window is a candidate."""
    from services.insights import agent_call

    incoming = [i for i in (insight_ids or []) if isinstance(i, str)] if isinstance(insight_ids, list) else []
    from services.insights import semantic
    if semantic.enabled(ctx):
        return await semantic.analyse(ctx, incoming)
    reason = blocked_reason(ctx)
    if reason:
        ctx.notes["analyst"] = {"skipped": reason}
        return incoming
    as_of = ctx.clock.as_of
    since = as_of - timedelta(days=max(int(_param(ctx, "analyst_lookback_days")), ctx.clock.window_days))
    with ctx.session() as db:
        findings = findings_in(db, since, as_of)
    triggers = set(incoming) if isinstance(insight_ids, list) else None
    only = set(ctx.params.get("analyst_only") or [])  # operator rerun of named companies
    if only:
        findings = [f for f in findings if only & set(f.entities)]
    picked = [(e, r) for e, r in pick_entities(findings, triggers=triggers, limit=int(_param(ctx, "analyst_max_entities")))
              if not only or e in only]
    budget = float(_param(ctx, "analyst_budget_usd"))
    start = agent_call.run_spent(ctx.run_id)  # the stage's own budget, not the whole run's spend
    records, created = [], []
    for entity, rows in picked:
        if agent_call.run_spent(ctx.run_id) - start >= budget:
            records.append({"entity": entity, "skipped": "budget"})
            continue
        try:
            rec = await analyse_entity(ctx, entity, rows, since=since)
        except Exception as exc:  # noqa: BLE001 - analysis adds insights; it never fails the pipeline
            logger.warning("analyst failed for %s: %s", entity, exc)
            rec = {"entity": entity, "error": f"{type(exc).__name__}: {exc}"[:300]}
        records.append(rec)
        created += rec.get("created") or []
    ctx.notes["analyst"] = {"candidates": len(picked), "created": len(created), "dossiers": records}
    return list(dict.fromkeys([*incoming, *created]))
