"""One-way risk table (HARNESS §3.5, daily_stock_analysis): the ``risk_reviewer`` may only DOWNGRADE a routing decision,
never raise it. A deterministic code table always runs; the agent runs on alert candidates when enabled and may push
further down. Code and agent are both shrink-only, so the result is the lower of the two. When the agent is
unavailable, abstains, is over budget or returns junk, the code table alone decides (``source = code``).

Code table (each row lowers the audience decision to at most ``digest``):

* ``contested``: T3 abstained or the judge left the claim contested, on a non-critical tier;
* ``single_social``: the only source is social / aggregator (source tier ``social``) with no corroboration;
* ``low_confidence``: reader confidence below 0.3;
* ``claim_caveated_low_tier``: the claim is caveated by T4 (review-band numbers) and the tier is below high.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from services.insights import agent_call
from services.insights.route import DECISION_ORDER, downgrade_only


@dataclass
class RiskResult:
    decisions: dict[str, str] = field(default_factory=dict)  # audience -> max decision allowed
    reasons: dict[str, list[str]] = field(default_factory=dict)
    source: str = "code"  # code | code+agent
    agent_reason: str | None = None


def code_table(ins: Any, audiences: list[str]) -> RiskResult:
    f = ins.features or {}
    rows: list[str] = []
    if f.get("contested") and ins.tier != "critical":
        rows.append("contested")
    if f.get("source_tier") == "social" and int(f.get("corroboration") or 1) < 2:
        rows.append("single_social")
    if ins.confidence is not None and ins.confidence < 0.3:
        rows.append("low_confidence")
    if (ins.field_status or {}).get("claim") == "caveated" and f.get("review_numbers") and \
            ins.tier not in ("critical", "high"):
        rows.append("claim_caveated_low_tier")
    out = RiskResult()
    for aud in audiences:
        out.decisions[aud] = "digest" if rows else "alert"
        out.reasons[aud] = [f"code:{r}" for r in rows]
    return out


def _agent_decisions(parsed: dict[str, Any], audiences: list[str]) -> dict[str, str]:
    d = parsed.get("downgrade_to")
    if isinstance(d, str) and d in DECISION_ORDER:
        return {a: d for a in audiences}
    if isinstance(d, dict):
        return {a: v for a, v in d.items() if a in audiences and v in DECISION_ORDER}
    return {}


async def review(ins: Any, audiences: list[str], *, use_agent: bool = True, run_id: str | None = None,
                 clock: Any = None, budget_usd: float | None = None, view: Any = None) -> RiskResult:
    res = code_table(ins, audiences)
    if not use_agent or not audiences:
        return res
    brief = (f"Insight under review (tier {ins.tier}, type {ins.type}): {ins.claim}\n"
             f"Audiences being alerted: {', '.join(audiences)}\nField status: {ins.field_status}\n"
             f"Data limitations: {ins.data_limitations}\n"
             "You may only lower a decision (alert -> digest -> suppress). Return JSON "
             '{"downgrade_to": "alert"|"digest"|"suppress" or {audience: decision}, "reasons": ["..."]}.')
    out, why = await agent_call.call("risk_reviewer", brief, evidence_pack=list(ins.evidence_ids or []), clock=clock,
                                     parent_run=run_id, budget_usd=budget_usd, view=view)
    parsed = agent_call.parse_json(out["answer"]) if out else None
    agent = _agent_decisions(parsed, audiences) if parsed else {}
    if not agent:
        res.agent_reason = why if out is None else "unparseable"
        return res
    res.source = "code+agent"
    reasons = [str(r)[:200] for r in (parsed.get("reasons") or [])][:3]
    for aud, dec in agent.items():
        before = res.decisions.get(aud, "alert")
        after = downgrade_only(before, dec)  # one-way: an agent "upgrade" is ignored
        if after != before:
            res.decisions[aud] = after
            res.reasons.setdefault(aud, []).extend([f"agent:{r}" for r in reasons] or ["agent"])
    return res
