"""Re-apply the active materiality, scoring and routing rules to stored insights.

Used after a rules change, so existing insights are tiered the way new ones would be, without re-reading sources or
calling a model: each insight already stores its deterministic features and its 0-3 ratings. Only the tier, its
rationale, the materiality/scoring trace and the per-audience routing decision are rewritten; every change is kept in
``insights.history`` (database trigger). No alert is created or sent: an alert is about something arriving now, and re-alerting on
weeks-old content would be noise. Dry run by default.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from db.insight_models import Insight, WhyFlagged
from services.config import store
from services.insights import rate as rate_mod
from services.insights import rules as rules_mod


def _rated_inputs(features: dict[str, Any]) -> dict[str, Any]:
    """Same derivations as ``insights.features`` (novelty fallback, rated inputs) for insights stored before them."""
    f = dict(features)
    ratings = (f.get("rating") or {}).get("ratings") or {}
    if f.get("novelty") is None and isinstance((ratings.get("novelty") or {}).get("score"), int):
        f["novelty"], f["novelty_source"] = round(ratings["novelty"]["score"] / 3, 4), "rated"
    for key, name in (("rated_materiality", "materiality"), ("rated_ai_relevance", "ai_team_relevance")):
        score = (ratings.get(name) or {}).get("score")
        f[key] = score if isinstance(score, int) else None
    return f


def retier(db, *, pack: str, apply: bool = False, namespace: str = "live:frontier") -> dict[str, Any]:
    mat = store.get_active(db, pack, "rules", "materiality").body
    routing = store.get_active(db, pack, "rules", "routing").body
    try:
        scoring = rate_mod.scoring_config(store.get_active(db, pack, "rules", "scoring").body)
    except store.ConfigNotFound:
        scoring = None
    from services.workspaces.runtime import resolved_settings
    audiences = [a["id"] for a in resolved_settings(db)["audiences"]]
    out: dict[str, Any] = {"checked": 0, "retiered": 0, "rerouted": 0, "changes": [], "applied": apply}
    rows = db.execute(select(Insight, WhyFlagged).join(WhyFlagged, WhyFlagged.insight_id == Insight.id)
                      .where(Insight.namespace == namespace, Insight.pack == pack)).all()
    for ins, wf in rows:
        out["checked"] += 1
        f = _rated_inputs(ins.features or {})
        m = rules_mod.evaluate(mat, f)
        tier, rationale = m.first.get("tier") or "low", m.first.get("rationale") or ""
        trace = {**(wf.materiality or {}), "row": m.rows[0] if m.rows else None, "rationale": rationale,
                 "inputs": m.inputs, "engine": m.engine}
        if scoring is not None:
            moved, s = rate_mod.adjust_tier(tier, f, ((f.get("rating") or {}).get("ratings")), scoring)
            if s is not None:
                trace["scoring"] = s
                f["rating"] = {**(f.get("rating") or {}), "score": s["score"], "base_tier": s["base_tier"],
                               "move": s["move"], "formula": s["formula"]}
                if moved != tier:
                    rationale = f"{rationale} (rated score {s['score']:.2f}: {s['move']} from {tier})"
                    tier = moved
            trace["rationale"] = rationale
        inputs = {**f, "tier": tier, "type": ins.type, "exposure": f.get("exposure"),
                  "person_tier": f.get("person_tier"), "change_kind": ins.change_kind}
        new_routing = dict(wf.routing or {})
        rerouted = False
        for aud in audiences:
            r = rules_mod.evaluate(routing, {**inputs, "audience": aud})
            decision, rule = r.first.get("decision") or "suppress", r.rows[0] if r.rows else None
            prev = (new_routing.get(aud) or {})
            if prev.get("decision") != decision:
                rerouted = True
                new_routing[aud] = {**prev, "decision": decision, "rule": rule, "retiered": True}
        if tier == ins.tier and not rerouted:
            continue
        out["retiered"] += int(tier != ins.tier)
        out["rerouted"] += int(rerouted)
        out["changes"].append({"insight": ins.id, "type": ins.type, "from": ins.tier, "to": tier,
                               "row": trace["row"], "claim": ins.claim[:90],
                               "routing": {a: v["decision"] for a, v in new_routing.items()}})
        if apply:  # the insights history trigger snapshots the previous row
            ins.tier, ins.tier_rationale, ins.features = tier, rationale, f
            wf.materiality, wf.features, wf.routing = trace, f, new_routing
    if apply:
        db.flush()
    return out
