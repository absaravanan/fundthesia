"""Bull vs bear review (HARNESS §3.6.1), run in SHADOW mode beside the single pass.

Triggers (code-gated, never the agent's choice): tier critical/high with a forecast; a contested T3; a held position
above 5 % NAV on the exposure path (FEATURES D5: BIT's Devil's Advocate counter-reading). Flow: freeze the evidence
pack → blind openings (bull, bear in parallel), each with its own probability that the call is right → T1–T2 strike
(sentences citing ids outside the pack, quotes that are not verbatim in the cited evidence, and numbers that drift
from it are struck) → one rebuttal each → cross-family judge (lean, p, width, cruxes, falsifiers) → risk veto
(downgrade only) → cruxes become watch conditions → bull, bear and judge p frozen into the decision log.

Shadow mode never changes the insight's tier; the debate record is the measurement.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import Debate, DecisionLog, FollowUp, Insight
from db.types import new_id
from services.verify import numbers as t2_numbers
from services.verify import quotes as t2_quotes
from services.verify.citations import EV
from services.verify.ledger import freeze_forecast

TRIGGER_TIERS = ("critical", "high")
NAV_THRESHOLD = 0.05
QUOTE = re.compile(r"[\"“]([^\"”]{12,})[\"”]")
P_ASK = ('End with one JSON line {"p": <probability 0-1 that the call above is right, from your side\'s reading>}.')


def held_above_nav(ins: Insight, threshold: float = NAV_THRESHOLD) -> list[str]:
    return sorted({p["ticker"] for p in (ins.exposure_paths or [])
                   if p.get("held") and (p.get("fund_weight") or 0) > threshold})


def trigger_for(ins: Insight) -> str | None:
    if ins.tier in TRIGGER_TIERS and ins.forecast is not None:
        return "high_tier_forecast"
    if (ins.features or {}).get("contested"):
        return "contested"
    if held_above_nav(ins):
        return "held_above_5pct_nav"
    return None


def should_debate(ins: Insight) -> bool:
    return trigger_for(ins) is not None


def _parse(answer: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", answer or "", re.DOTALL)
    try:
        return json.loads(m.group(0)) if m else {"text": answer}
    except json.JSONDecodeError:
        return {"text": answer}


def side_p(answer: str) -> tuple[str, float | None]:
    """Split a side's answer into (argument text, its own p) — the p comes from a trailing JSON object."""
    for m in reversed(list(re.finditer(r"\{[^{}]*\}", answer or ""))):
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            continue
        p = obj.get("p") if isinstance(obj, dict) else None
        if isinstance(p, (int, float)) and 0 <= float(p) <= 1:
            return (answer[:m.start()] + answer[m.end():]).strip(), float(p)
    return answer or "", None


def code_p(base: float, kept: int, side: str) -> float:
    """Fallback when a side gives no p: move from the single-pass p by 0.05 per surviving cited sentence (≤ 3)."""
    step = 0.05 * min(kept, 3)
    return round(min(0.95, max(0.05, base + step if side == "bull" else base - step)), 3)


def _evidence_texts(pack: list[str]) -> dict[str, str]:
    from db.platform_models import SourceItem
    from services.evidence.store import get_many

    out: dict[str, str] = {}
    with SessionLocal() as db:
        for eid, ev in get_many(db, pack).items():
            val = ev.value if isinstance(ev.value, str) else json.dumps(ev.value, default=str)
            src = db.get(SourceItem, ev.source_item_id) if ev.source_item_id else None
            out[eid] = f"{val}\n{(src.text or '') if src else ''}"
    return out


def strike(argument: str, pack: set[str], ev_texts: dict[str, str] | None = None) -> tuple[str, list[str]]:
    """T1–T2 on debate arguments. A sentence is struck when it cites nothing (or ids outside the frozen pack), when
    a quoted passage is not verbatim in the cited evidence, or when a number drifts > 10 % from the cited evidence."""
    kept, struck = [], []
    for s in re.split(r"(?<=[.!?])\s+", argument or ""):
        if not s.strip():
            continue
        ids = set(EV.findall(s))
        ok = bool(ids) and ids <= pack
        if ok and ev_texts is not None:
            cited = " \n".join(ev_texts.get(i, "") for i in ids)
            for q in QUOTE.findall(s):
                if not t2_quotes.is_verbatim(q, cited):
                    ok = False
            body = EV.sub("", s)
            if ok and t2_numbers.parse(body):
                if any(r.verdict == "redact" for r in t2_numbers.check_text(body, [cited])):
                    ok = False
        (kept if ok else struck).append(s)
    return " ".join(kept), struck


def _n_kept(text: str) -> int:
    return len([s for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()])


async def review(insight_id: str, *, trigger: str = "auto", run_id: str | None = None, shadow: bool = True
                 ) -> dict[str, Any]:
    from services.agents_v2.runner import run_agent
    from services.insights.route import downgrade_only

    with SessionLocal() as db:
        ins = db.get(Insight, insight_id)
        pack = list(ins.evidence_ids)
        claim, forecast = ins.claim, ins.forecast
        held = held_above_nav(ins)
    ev_texts = _evidence_texts(pack)
    counter = f"\nHeld above 5% NAV: {', '.join(held)} — give the strongest counter-reading." if held else ""
    brief = f"Call under review: {claim}\nForecast: {forecast}\nFrozen evidence pack: {', '.join(pack)}{counter}"
    bull, bear = await asyncio.gather(
        run_agent("bull_analyst", "Opening (blind): " + brief + "\n" + P_ASK, evidence_pack=pack, parent_run=run_id),
        run_agent("bear_analyst", "Opening (blind): " + brief + "\n" + P_ASK, evidence_pack=pack, parent_run=run_id))
    bull_arg, bull_p = side_p(bull["answer"])
    bear_arg, bear_p = side_p(bear["answer"])
    bull_txt, s1 = strike(bull_arg, set(pack), ev_texts)
    bear_txt, s2 = strike(bear_arg, set(pack), ev_texts)
    rb_bull, rb_bear = await asyncio.gather(
        run_agent("bull_analyst", f"Rebut the bear (one round): {bear_txt}\n{brief}\n{P_ASK}", evidence_pack=pack,
                  parent_run=run_id),
        run_agent("bear_analyst", f"Rebut the bull (one round): {bull_txt}\n{brief}\n{P_ASK}", evidence_pack=pack,
                  parent_run=run_id))
    rb1_arg, rb1_p = side_p(rb_bull["answer"])
    rb2_arg, rb2_p = side_p(rb_bear["answer"])
    rb1, s3 = strike(rb1_arg, set(pack), ev_texts)
    rb2, s4 = strike(rb2_arg, set(pack), ev_texts)
    base = float((forecast or {}).get("p") or 0.5)
    bull_final = rb1_p if rb1_p is not None else bull_p
    bear_final = rb2_p if rb2_p is not None else bear_p
    p_src = {"bull": "agent" if bull_final is not None else "code", "bear": "agent" if bear_final is not None else "code"}
    if bull_final is None:
        bull_final = code_p(base, _n_kept(bull_txt) + _n_kept(rb1), "bull")
    if bear_final is None:
        bear_final = code_p(base, _n_kept(bear_txt) + _n_kept(rb2), "bear")
    judge = await run_agent("debate_judge", "Return JSON {lean: bull|bear|neutral, p, width, cruxes: [..], falsifiers: [..]}."
                            f"\nBULL: {bull_txt}\nBULL REBUTTAL: {rb1}\nBEAR: {bear_txt}\nBEAR REBUTTAL: {rb2}\n{brief}",
                            evidence_pack=pack, parent_run=run_id)
    verdict = _parse(judge["answer"])
    risk = await run_agent("risk_reviewer", f"Downgrade only. Current tier {ins.tier}. Return JSON {{downgrade_to}}."
                           f"\n{brief}\nJudge: {verdict}", evidence_pack=pack, parent_run=run_id)
    veto = _parse(risk["answer"]).get("downgrade_to")
    with SessionLocal() as db:
        ins = db.get(Insight, insight_id)
        from db.workflow_privacy import workflow_is_private
        from infra.workspace import current_scope
        personal = trigger == "deep_dive" or workflow_is_private(db, run_id)
        d = Debate(id=new_id("deb"), insight_id=insight_id, trigger=trigger, pack=pack, shadow=shadow,
                   visibility="private" if personal else "workspace", owner_id=current_scope().user_id if personal else None,
                   bull={"opening": bull_txt, "rebuttal": rb1, "p": bull_final, "p_source": p_src["bull"]},
                   bear={"opening": bear_txt, "rebuttal": rb2, "p": bear_final, "p_source": p_src["bear"]},
                   rebuttals={"bull": rb1, "bear": rb2, "width": round(bull_final - bear_final, 4),
                              "held_above_5pct_nav": held},
                   struck=[*s1, *s2, *s3, *s4], judge=verdict,
                   risk_veto={"requested": veto, "applied": downgrade_only(ins.tier, veto) if veto and not personal and not shadow else ins.tier})
        db.add(d)
        if not personal:
            ins.debate_ref = d.id
            if not shadow and veto:
                ins.tier = downgrade_only(ins.tier, veto)
        for crux in (verdict.get("cruxes") or [])[:5] if not personal else []:
            db.add(FollowUp(id=new_id("fu"), insight_id=insight_id, kind="crux", text=str(crux)[:400],
                            entities=ins.entities, rule={"entities": ins.entities, "keywords": str(crux).split()[:6]}))
        if forecast and not personal:
            original = db.scalar(select(DecisionLog).where(DecisionLog.insight_id == ins.id, DecisionLog.source == 'single')
                .order_by(DecisionLog.seq.desc()).limit(1))
            t0 = original.t0 if original else ins.available_at
            original_context = (original.forecast_context or {}) if original else {}
            probability_event = forecast.get('probability_event') if original_context.get('probability_event') == forecast.get('probability_event') else None
            for src, p in (("bull", bull_final), ("bear", bear_final), ("judge", verdict.get("p"))):
                if p is not None:
                    freeze_forecast(db, insight_id=insight_id, t0=t0, source=src, agent=f"{src}", insight_type=ins.type,
                                    ticker=forecast["ticker"], direction=forecast["direction"], p=float(p),
                                    horizon_days=forecast.get("horizon_days"), probability_event=probability_event,
                                    session_anchor=original_context.get('session_anchor', 'explicit_session_date'), shadow=shadow)
        db.commit()
        return {"debate_id": d.id, "judge": verdict, "struck": len(d.struck), "veto": d.risk_veto, "shadow": shadow,
                "bull_p": bull_final, "bear_p": bear_final}


def debates_for(db, insight_id: str) -> list[Debate]:
    return list(db.execute(select(Debate).where(Debate.insight_id == insight_id)).scalars())
