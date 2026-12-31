"""Probes (HARNESS §3.7, ARCHITECTURE §8.6 / §8.13): how much do our tiers rely on WHO rather than WHAT?

* Blind mode, rules level (always computable): re-evaluate the materiality table with the brand features masked
  (lab tier and person tier set to "unknown") and report the share of insights whose tier is unchanged.
* Blind mode, model level: the reader re-reads each frozen gate case with entity names replaced by aliases
  (``quality.blind``); score = share of cases whose type/relevance are unchanged. Served by the gateway, so
  ``cache_only`` reports misses instead of a number when the blinded reads were never recorded.
* Source dropout: drop each source (connector type) in turn; insights whose every member item came from it vanish,
  the rest lose corroboration. Report per source the share of material insights that survive and Kendall τ of the
  remaining ranking against the base ranking.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import select

from db.insight_models import Insight
from services.evals import quality, ranking
from services.features import operators as op
from services.insights import rules as rules_mod

BRAND_FEATURES = {"lab_tier": 9, "person_tier": 9}


def _tier(mat: dict[str, Any], features: dict[str, Any]) -> str:
    return rules_mod.evaluate(mat, features, engine="python").first.get("tier", "low")


def blind_rules(mat: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    if not items:
        return {"n": 0, "score": None, "reason": "no insights/cases to probe"}
    changed = []
    for it in items:
        f = it["features"]
        if _tier(mat, f) != _tier(mat, {**f, **BRAND_FEATURES}):
            changed.append(it["id"])
    return {"n": len(items), "tier_unchanged_share": round(1 - len(changed) / len(items), 4),
            "changed": changed[:20], "score": round(1 - len(changed) / len(items), 4)}


def aliases(case: dict[str, Any]) -> list[str]:
    names = []
    for e in case.get("entities", []):
        tail = e.split(":", 1)[-1]
        names += [tail.replace("_", " "), tail.split("_")[-1]]
    return [n for n in names if len(n) > 2]


async def blind_model(cases: list[dict[str, Any]], *, live: bool) -> dict[str, Any]:
    from services.evals import gate

    store = gate.load_responses()
    cand = gate.repo_candidate()
    plain = gate.stored_responder(store, live=False)
    agree, misses = [], 0
    for c in cases:
        bc = dict(c, id=f"{c['id']}__blind", documents=quality.blind(c["documents"], aliases(c)))
        a = await plain(cand, c)
        b = await gate.stored_responder(store, live=live)(cand, bc)
        if a is None or b is None:
            misses += 1
            continue
        try:
            ja, jb = gate_json(a), gate_json(b)
        except Exception:  # noqa: BLE001
            misses += 1
            continue
        agree.append(int(ja.get("type") == jb.get("type") and ja.get("relevant") == jb.get("relevant")))
    if not agree:
        return {"n": 0, "score": None, "misses": misses,
                "reason": "blinded reads not in the LLM cache (record them once with `eval-record --live --probes`, which spends)"}
    return {"n": len(agree), "score": round(sum(agree) / len(agree), 4), "misses": misses}


def gate_json(content: str) -> dict[str, Any]:
    from services.llm.gateway import parse_json

    return parse_json(content)


def source_dropout(db, mat: dict[str, Any]) -> dict[str, Any]:
    from services.evals.baselines import story_items

    ins = db.execute(select(Insight).where(Insight.status.in_(("verified", "caveated", "published")))).scalars().all()
    if not ins:
        return {"sources": {}, "score": None, "reason": "no verified insights in the DB"}
    members = story_items(db, [i.story_id for i in ins])
    items = [{"id": i.story_id, "features": dict(i.features or {}),
              "sources": {m.connector_type for m in members.get(i.story_id, [])}} for i in ins]
    base = ranking.rank_by_rules(items, mat)
    material = {i["id"] for i in items if _tier(mat, i["features"]) in ("critical", "high")}
    out: dict[str, Any] = {}
    srcs = sorted({s for i in items for s in i["sources"]})
    for src in srcs:
        kept = []
        for i in items:
            rest = i["sources"] - {src}
            if not rest and i["sources"]:
                continue
            f = dict(i["features"])
            if src in i["sources"]:
                f["corroboration"] = max(1, int(f.get("corroboration") or 1) - 1)
            kept.append({"id": i["id"], "features": f})
        survived = material & {k["id"] for k in kept}
        out[src] = {"insights_left": len(kept), "material_survival": round(len(survived) / len(material), 4)
                    if material else None,
                    "kendall_tau_top": op.kendall_tau(base[:20], ranking.rank_by_rules(kept, mat)[:20])}
    vals = [v["material_survival"] for v in out.values() if v["material_survival"] is not None]
    worst = min(out.items(), key=lambda kv: kv[1]["material_survival"] or 1.0)[0] if out else None
    return {"sources": out, "score": round(min(vals), 4) if vals else None, "most_relied_on": worst,
            "n_insights": len(items)}


def run(db, mat: dict[str, Any], cases: list[dict[str, Any]]) -> dict[str, Any]:
    ins = db.execute(select(Insight).where(Insight.status.in_(("verified", "caveated", "published")))).scalars().all()
    db_items = [{"id": i.id, "features": i.features or {}} for i in ins]
    by: dict[str, Any] = defaultdict(dict)
    by["blind_rules_insights"] = blind_rules(mat, db_items)
    by["blind_rules_fixture"] = blind_rules(mat, [{"id": c["id"], "features": c["features"]} for c in cases])
    by["source_dropout"] = source_dropout(db, mat)
    return dict(by)
