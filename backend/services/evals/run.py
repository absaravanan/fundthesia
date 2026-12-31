"""``make eval``: regenerate every number for the design doc into ``docs/eval_numbers.json`` with a run fingerprint,
and the CI promotion gate (``--gate``).

Sections (each value may be ``null`` with a ``reason`` when its data is user-gated or the cache lacks it):
L1/L2/L4 on the frozen gate fixtures (schema, quote verification, claim groundedness, rubric, pairwise both orders);
L3 trajectories (≥ 3 runs per scenario); L5 forward test from frozen alerts; ranking vs recency / engagement /
seed-similarity baselines on gold labels; rule sensitivity (Kendall τ); event study + tier-vs-proxy with a
permutation test; entity-resolution F1; settlement scorecards (Brier, PM cost), decay watch; gold-set agreement (κ)
and gate recall; time-to-BIT; calibration / held-out event sets with the recall probe; debate lift; probes (blind
mode, source dropout); the trial count (multiple-testing denominator).

``--gate``: the candidate change in the working tree is evaluated against the champion on the frozen fixtures
(``services.evals.gate``) and, when a previous passing gate run exists in this DB, no headline metric may fall below
it. A rejection writes a rejected trial and exits non-zero.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

import settings
from db.base import SessionLocal
from db.eval_models import EvalRun, GoldLabel
from db.insight_models import Insight
from db.types import new_id, sha256
from db.workflow_models import StepRun
from services.evals import ranking, scorecard, settle, trials
from services.workflow.fingerprint import code_version

GATE_METRICS = ("ndcg_at_10", "precision_at_10", "quote_verification_rate", "er_f1")


def er_f1() -> float:
    from services.evals.baselines import er_f1 as _er

    return _er()["f1"]


def _null(reason: str) -> dict[str, Any]:
    return {"value": None, "reason": reason}


def _section(db, name: str, fn, out: dict[str, Any]) -> None:
    """Run one section inside a savepoint: a failure becomes ``null`` with the error, never a crash or a gap."""
    sp = db.begin_nested()
    try:
        out[name] = fn()
        sp.commit()
    except Exception as exc:  # noqa: BLE001
        sp.rollback()
        out[name] = _null(f"error: {type(exc).__name__}: {str(exc)[:200]}")


async def _asection(db, name: str, coro_fn, out: dict[str, Any]) -> None:
    sp = db.begin_nested()
    try:
        out[name] = await coro_fn()
        sp.commit()
    except Exception as exc:  # noqa: BLE001
        sp.rollback()
        out[name] = _null(f"error: {type(exc).__name__}: {str(exc)[:200]}")


def _materiality(db) -> dict[str, Any]:
    from services.config.store import ConfigNotFound, ConfigView

    try:
        return ConfigView(db=db, pack="frontier").body("rules", "materiality")
    except (ConfigNotFound, KeyError):
        return json.loads((settings.PACKS_DIR / "frontier" / "rules" / "materiality.json").read_text())


def compute(db, *, audience: str = "investment") -> dict[str, Any]:
    """Database-backed numbers (sync)."""
    from services.evals import baselines, decay, forward, gold, probes
    from services.evals.gate import load_cases

    mat = _materiality(db)
    ins = db.execute(select(Insight).where(Insight.status.in_(("verified", "caveated", "published")))).scalars().all()
    items = [{"id": i.story_id, "features": i.features or {}, "available_at": str(i.available_at)} for i in ins]
    labels = {g.story_id: g.label for g in db.execute(select(GoldLabel).where(
        GoldLabel.audience == audience, GoldLabel.rater.like("user:%"), GoldLabel.split == "validation")).scalars()
        if g.story_id}
    m: dict[str, Any] = {"n_insights": len(ins), "n_gold": len(labels)}
    labelled = [i for i in items if i["id"] in labels]
    if labelled:
        gains = {k: ranking.GAIN.get(v, 0) for k, v in labels.items()}
        relevant = {k for k, v in labels.items() if v in ("critical", "high")}
        rules_rank = ranking.rank_by_rules(labelled, mat)
        m["ndcg_at_10"] = ranking.ndcg_at_k(rules_rank, gains)
        m["precision_at_10"] = ranking.precision_at_k(rules_rank, relevant)
        _section(db, "baselines", lambda: baselines.ranking_baselines(db, labelled, gains, relevant), m)
        _section(db, "sensitivity", lambda: ranking.sensitivity(labelled, mat), m)
    else:
        reason = "no hand gold labels matching insights in this DB (user-gated: gold-import)"
        m["ndcg_at_10"] = m["precision_at_10"] = None
        m["baselines"] = m["sensitivity"] = _null(reason)
    v = db.execute(select(StepRun).where(StepRun.step == "verify")).scalars().all()
    rates = [s.detail.get("quote_verification_rate") for s in v if s.detail.get("quote_verification_rate") is not None]
    m["quote_verification_rate"] = round(sum(rates) / len(rates), 4) if rates else None
    er = baselines.er_f1()
    m["er_f1"], m["er"] = er["f1"], er
    now = datetime.now(timezone.utc)
    _section(db, "event_study", lambda: baselines.event_study(db, list(ins)), m)
    _section(db, "settlement", lambda: settle.settle_due(db, now), m)
    _section(db, "scorecards", lambda: scorecard.build(db, period=now.strftime("%Y-%m")), m)
    _section(db, "decay_watch", lambda: decay.check(db, now, notify=False), m)
    _section(db, "forward_test_L5", lambda: forward.forward_test(db), m)
    _section(db, "gold_agreement", lambda: {"labels": gold.agreement(db, audience=audience),
                                            "material_vs_not": gold.agreement(db, audience=audience, binary=True)}, m)
    _section(db, "gate_recall", lambda: gold.gate_recall(db, audience=audience), m)
    _section(db, "time_to_bit", lambda: baselines.time_to_bit(db), m)
    _section(db, "debate_lift", lambda: baselines.debate_lift(db), m)
    _section(db, "probes", lambda: probes.run(db, mat, load_cases()), m)
    m["trial_count"] = trials.trial_count(db)
    return m


async def compute_async(db, *, scripted: bool = False, live: bool = False) -> dict[str, Any]:
    """Numbers that go through the LLM gateway or the agent runtime (cache_only unless ``live``)."""
    from services.evals import baselines, gate, probes, quality, trajectories

    m: dict[str, Any] = {}

    async def fixtures() -> dict[str, Any]:
        cand = gate.repo_candidate()
        store = gate.load_responses()
        cases = gate.load_cases()
        res = await gate.evaluate(cand, cases, gate.stored_responder(store, live=live))
        means = {k: round(sum(v[k] for v in res["per_case"].values()) / len(cases), 4) for k in gate.METRICS}
        champ = gate.Candidate({k: gate.Component(k, h, cand.components[k].body if k in cand.components else h)
                                for k, h in gate.load_champion().get("components", {}).items()})
        base = await gate.evaluate(champ, cases, gate.stored_responder(store, live=False))

        def code_judge(case):
            async def j(a: str, b: str) -> str:
                sa, sb = (sum(gate.score_case(case, x).values()) for x in (a, b))
                return "A" if sa > sb else "B" if sb > sa else "tie"
            return j

        pw, pw_llm, misses = [], [], 0
        for c in cases:
            a, b = await gate.stored_responder(store, live=False)(champ, c), \
                await gate.stored_responder(store, live=live)(cand, c)
            if a is None or b is None:
                continue
            pw.append((await quality.pairwise(code_judge(c), a, b))["winner"])
            j = await quality.llm_pairwise_judge(c["title"])
            r = await quality.pairwise(j, a, b)
            if "abstain" in (r["first"], r["second"]):
                misses += 1
            else:
                pw_llm.append(r["winner"])
        return {"L1_schema_ok": means["schema_ok"], "L2_quote_rate": means["quote_rate"],
                "L4_groundedness": means["groundedness"], "L4_rubric": means["rubric"], "misses": res["misses"],
                "champion_rubric": round(sum(v["rubric"] for v in base["per_case"].values()) / len(cases), 4),
                "pairwise_code": {"n": len(pw), "challenger_wins": pw.count("b"), "champion_wins": pw.count("a"),
                                  "ties": pw.count("tie")},
                "pairwise_llm": {"n": len(pw_llm), "challenger_wins": pw_llm.count("b"),
                                 "champion_wins": pw_llm.count("a"), "ties": pw_llm.count("tie"),
                                 "judge_cache_misses": misses} if pw_llm else
                _null(f"judge responses not cached ({misses} misses); judge runs only live or from llm_cache")}

    await _asection(db, "fixtures_L1_L2_L4", fixtures, m)
    await _asection(db, "trajectories_L3", lambda: trajectories.run_scenarios(scripted=scripted), m)
    await _asection(db, "blind_model_probe", lambda: probes.blind_model(gate.load_cases(), live=live), m)

    async def events() -> dict[str, Any]:
        evs = baselines.load_event_sets()
        if not evs:
            return _null("data/eval/event_sets.json has no events")
        probed = await baselines.recall_probe(evs)
        return {"sets": {k: probed[k] for k in ("held_out", "calibration", "probe_misses")},
                "events": probed["events"], "held_out_recall": baselines.event_recall(db, probed["events"])}

    await _asection(db, "event_sets", events, m)
    return m


def gate(db, metrics: dict[str, Any]) -> dict[str, Any]:
    """Headline-metric regression check against the last passing gate run in THIS database (when there is one)."""
    champ = db.execute(select(EvalRun).where(EvalRun.suite == "gate", EvalRun.passed.is_(True))
                       .order_by(EvalRun.created_at.desc()).limit(1)).scalar_one_or_none()
    worse = []
    if champ:
        for k in GATE_METRICS:
            a, b = (champ.metrics or {}).get(k), metrics.get(k)
            if a is not None and b is not None and b < a - 1e-9:
                worse.append({"metric": k, "champion": a, "challenger": b})
    t = trials.open_trial(db, hypothesis="CI promotion gate (headline metrics vs last passing run)",
                          config={"code": code_version()}, author="ci")
    t.decision, t.decided_by = ("rejected" if worse else "promoted"), "code"
    t.reason = json.dumps(worse) if worse else "no metric below champion"
    return {"passed": not worse, "worse": worse, "trial_id": t.id}


def _fingerprint(out: dict[str, Any]) -> str:
    from services.evals.gate import GATE_DIR

    fixtures = {p.name: sha256(p.read_text())[:12] for p in sorted(GATE_DIR.glob("*")) if p.is_file()}
    return sha256({"metrics": out["metrics"], "code": code_version(), "fixtures": fixtures})[:16]


def run_all(*, gate_mode: bool = False, gate: bool | None = None, cache_only: bool = True, scripted: bool = False,
            overrides: dict[str, Any] | None = None, write: bool = True) -> dict[str, Any]:
    from services.evals import gate as gate_mod

    gate_mode = gate_mode or bool(gate)
    if cache_only:
        os.environ["LLM_MODE"] = "cache_only"
    with SessionLocal() as db:
        metrics = compute(db)
        metrics.update(asyncio.run(compute_async(db, scripted=scripted, live=not cache_only)))
        g: dict[str, Any] = {"passed": None}
        if gate_mode:
            pg = asyncio.run(gate_mod.run_gate(db, overrides=overrides, cache_only=cache_only))
            hm = globals()["gate"](db, metrics)
            g = {"passed": bool(pg["passed"] and hm["passed"]), "promotion": pg, "headline": hm,
                 "trial_id": pg.get("trial_id")}
        out = {"generated_at": datetime.now(timezone.utc).isoformat(), "code": code_version(),
               "llm_mode": os.getenv("LLM_MODE", "cache_only"),
               "metrics": json.loads(json.dumps(metrics, default=str)), "gate": json.loads(json.dumps(g, default=str))}
        fp = _fingerprint(out)
        out["fingerprint"] = fp
        db.add(EvalRun(id=new_id("eval"), suite="gate" if gate_mode else "full", level="L1-L5", fingerprint=fp,
                       card={"code": code_version(), "llm_mode": out["llm_mode"]}, metrics=out["metrics"],
                       passed=g["passed"], trial_id=g.get("trial_id")))
        db.commit()
    if write:
        path = settings.ROOT / "docs" / "eval_numbers.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, indent=2, default=str, sort_keys=True))
    if gate_mode and not g["passed"]:
        reasons = (g.get("promotion") or {}).get("reasons") or (g.get("headline") or {}).get("worse")
        raise SystemExit(f"promotion gate REJECTED: {reasons}")
    return out
