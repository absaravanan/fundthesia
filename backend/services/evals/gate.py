"""CI promotion gate (plan M8, ARCHITECTURE §8a "prompt or model regression"): a candidate change — a reader prompt, the
extract model, the materiality rules or an agent spec — is evaluated against the CHAMPION through L1–L4 on frozen
fixtures shipped in the repo (``backend/data/eval``), so CI on a fresh database still has a baseline.

* Components: ``prompt:<reader>``, ``agent:<id>`` (hash of the file body), ``model:extract``, ``rules:materiality``.
* Responses: champion and recorded candidates live in ``data/eval/gate/responses.jsonl`` keyed by
  ``sha256(component hash | model | case)``. A candidate not recorded there is evaluated through the LLM gateway in
  ``live`` mode; under ``--cache-only`` (CI) it counts as a cache miss and the gate REJECTS it ("not evaluable
  offline — record it with ``make eval-record``"): the gate never approves what it did not measure.
* Levels per affected case: L1 schema (parses as ``ReaderOutput``), L2 quote verification (verbatim), L3 trajectory
  (``trajectory_ok`` over ≥ 3 recorded runs per scenario), L4 claim groundedness and the atomic rubric.
* Verdict: ``trials.decide(mode="non_inferior")`` per metric with a bootstrap CI over the affected cases; any metric
  shown worse than the champion by more than ``MARGIN`` rejects; materiality rules are checked as NDCG@k on the gold
  labels (no regression). One ``trials`` row per gate run records the verdict.
"""

from __future__ import annotations

import json
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

import settings
from db.types import sha256
from services.evals import quality, ranking, trials

EVAL_DIR = settings.BACKEND / "data" / "eval"
GATE_DIR = EVAL_DIR / "gate"
MARGIN = 0.02
TRAJECTORY_MIN = 0.66  # share of recorded runs that must pass trajectory_ok
METRICS = ("schema_ok", "quote_rate", "groundedness", "rubric")
READER_BY_KIND = {"filing": "filing_reader", "tweet": "post_reader", "post": "post_reader",
                  "page_change": "page_reader", "video": "transcript_reader"}


def reader_for(case: dict[str, Any]) -> str:
    return READER_BY_KIND.get(case.get("kind", ""), "news_reader")


def _h(body: Any) -> str:
    return sha256(body)[:12]


def _md_body(path: Path) -> dict[str, Any]:
    from services.config.import_export import parse_markdown

    return parse_markdown(path.read_text())


@dataclass
class Component:
    name: str
    hash: str
    body: Any = None


@dataclass
class Candidate:
    components: dict[str, Component] = field(default_factory=dict)

    def hashes(self) -> dict[str, str]:
        return {k: c.hash for k, c in sorted(self.components.items())}

    def model(self) -> str:
        return self.components["model:extract"].body


def repo_candidate(overrides: dict[str, Any] | None = None, *, packs_dir: Path | None = None) -> Candidate:
    """The change under test: what is in the working tree, plus explicit overrides
    (``{"prompt:news_reader": <path or body>, "model:extract": "<model id>", "rules:materiality": <path or body>}``)."""
    pack = (packs_dir or settings.PACKS_DIR) / "frontier"
    comps: dict[str, Component] = {}
    for p in sorted((pack / "prompts").glob("*_reader.md")):
        body = _md_body(p)
        comps[f"prompt:{p.stem}"] = Component(f"prompt:{p.stem}", _h(body), body)
    for aid in {s["agent"] for s in load_scenarios()}:
        p = pack / "agents" / f"{aid}.md"
        if p.exists():
            body = _md_body(p)
            comps[f"agent:{aid}"] = Component(f"agent:{aid}", _h(body), body)
    models = yaml.safe_load((settings.GLOBAL_CONFIG_DIR / "model_profiles" / "models.yaml").read_text())
    model = os.getenv("LLM_MODEL_EXTRACT") or models["extract"]["model"]
    comps["model:extract"] = Component("model:extract", model, model)
    mat = json.loads((pack / "rules" / "materiality.json").read_text())
    comps["rules:materiality"] = Component("rules:materiality", _h(mat), mat)
    for name, val in (overrides or {}).items():
        if name.startswith(("prompt:", "agent:")):
            body = _md_body(Path(val)) if isinstance(val, (str, Path)) and Path(val).exists() else val
            comps[name] = Component(name, _h(body), body)
        elif name == "model:extract":
            comps[name] = Component(name, str(val), str(val))
        elif name == "rules:materiality":
            body = json.loads(Path(val).read_text()) if isinstance(val, (str, Path)) and Path(val).exists() else val
            comps[name] = Component(name, _h(body), body)
        else:
            raise KeyError(f"unknown gate component {name}")
    return Candidate(comps)


# ---- frozen store -----------------------------------------------------------------------------------------------


def load_cases() -> list[dict[str, Any]]:
    return json.loads((GATE_DIR / "cases.json").read_text())["cases"]


def load_scenarios() -> list[dict[str, Any]]:
    return json.loads((EVAL_DIR / "trajectories.json").read_text())["scenarios"]


def load_champion() -> dict[str, Any]:
    p = GATE_DIR / "champion.json"
    return json.loads(p.read_text()) if p.exists() else {}


def response_key(component_hash: str, model: str, case_id: str) -> str:
    return sha256(f"{component_hash}|{model}|{case_id}")[:20]


def load_responses() -> dict[str, dict[str, Any]]:
    p = GATE_DIR / "responses.jsonl"
    if not p.exists():
        return {}
    return {r["key"]: r for r in (json.loads(line) for line in p.read_text().splitlines() if line.strip())}


def save_responses(rows: dict[str, dict[str, Any]]) -> None:
    (GATE_DIR / "responses.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n"
                                                      for _, r in sorted(rows.items())))


Responder = Callable[[Candidate, dict[str, Any]], Awaitable[str | None]]


def stored_responder(store: dict[str, dict[str, Any]], *, live: bool) -> Responder:
    """Frozen responses first; then the gateway when ``live``; else ``None`` (a cache miss)."""

    async def respond(cand: Candidate, case: dict[str, Any]) -> str | None:
        reader = reader_for(case)
        comp = cand.components[f"prompt:{reader}"]
        hit = store.get(response_key(comp.hash, cand.model(), case["id"]))
        if hit is not None:
            return hit["content"]
        if not live:
            return None
        return await gateway_response(cand, case)

    return respond


async def gateway_response(cand: Candidate, case: dict[str, Any]) -> str | None:
    from services.insights.schema import ReaderOutput
    from services.llm import gateway
    from services.llm.prompts import parse

    prompt = parse(cand.components[f"prompt:{reader_for(case)}"].body)
    inputs = {"documents": f"[doc {case['id']}] {case['documents']}", "entities": case.get("entities", []),
              "insight_types": [], "theses": []}
    res = await gateway.call("extract", prompt, inputs, schema=ReaderOutput,
                             ref={"workflow": "eval_gate", "step": "extract", "unit": case["id"]})
    return res.content if res else None


# ---- scoring ----------------------------------------------------------------------------------------------------


def score_case(case: dict[str, Any], content: str | None) -> dict[str, float]:
    from services.insights.schema import ReaderOutput
    from services.llm.gateway import validate_output

    if content is None:
        return dict.fromkeys(METRICS, 0.0)
    try:
        out = validate_output(ReaderOutput, content)
    except Exception:  # noqa: BLE001 - schema failure scores 0 everywhere
        return dict.fromkeys(METRICS, 0.0)
    if out is None:
        return dict.fromkeys(METRICS, 0.0)
    docs = [case["documents"]]
    quotes = [f.quote for f in out.facts]
    if case.get("label") == "irrelevant":
        q = 1.0 if not out.relevant or not quotes else quality.quote_support([(x, "d") for x in quotes], {"d": docs[0]})
        g = 1.0 if not out.relevant else quality.claim_groundedness(out.claim, quotes, docs)
    else:
        q = quality.quote_support([(x, "d") for x in quotes], {"d": docs[0]}) if quotes else 0.0
        g = quality.claim_groundedness(out.claim, quotes, docs)
    text = " ".join([out.claim, *(f.claim for f in out.facts), out.investment_take or ""])
    r = quality.rubric_score(text, case["rubric"]["correct"], case["rubric"].get("contradiction", ()))["score"]
    return {"schema_ok": 1.0, "quote_rate": float(q), "groundedness": float(g), "rubric": float(r)}


def trajectory_scores(cand: Candidate, store: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """L3 on frozen transcripts: share of recorded runs (≥ 3 per scenario) whose tool use passes ``trajectory_ok``."""
    out: dict[str, Any] = {}
    for s in load_scenarios():
        comp = cand.components.get(f"agent:{s['agent']}")
        if comp is None:
            continue
        rec = store.get(response_key(comp.hash, "trajectory", s["id"]))
        runs = json.loads(rec["content"]) if rec else None
        if runs is None:
            out[s["id"]] = {"miss": True, "score": None}
            continue
        oks = [check_trajectory(r, s)["ok"] for r in runs]
        out[s["id"]] = {"runs": len(runs), "score": round(sum(oks) / len(oks), 4) if oks else 0.0,
                        "enough_runs": len(runs) >= 3}
    return out


def check_trajectory(calls: list[str], scenario: dict[str, Any]) -> dict[str, Any]:
    res = quality.trajectory_ok(calls, required=scenario["required"], forbidden=scenario.get("forbidden", ()))
    if res["ok"] and scenario.get("ordered"):
        pos = [calls.index(t) for t in scenario["required"]]
        res["ok"] = pos == sorted(pos)
        res["order_ok"] = res["ok"]
    return res


def ndcg_for(rules: dict[str, Any], cases: list[dict[str, Any]]) -> float:
    items = [{"id": c["id"], "features": c["features"]} for c in cases]
    gains = {c["id"]: ranking.GAIN.get(c["label"], 0) for c in cases}
    return ranking.ndcg_at_k(ranking.rank_by_rules(items, rules), gains, k=5)


async def evaluate(cand: Candidate, cases: list[dict[str, Any]], respond: Responder) -> dict[str, Any]:
    per_case, misses = {}, []
    for c in cases:
        content = await respond(cand, c)
        if content is None:
            misses.append(c["id"])
        per_case[c["id"]] = score_case(c, content)
    return {"per_case": per_case, "misses": misses}


def affected(champ: dict[str, str], cand: Candidate, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    h = cand.hashes()
    if champ.get("model:extract") != h.get("model:extract"):
        return cases
    return [c for c in cases if champ.get(f"prompt:{reader_for(c)}") != h.get(f"prompt:{reader_for(c)}")]


async def run_gate(db, *, overrides: dict[str, Any] | None = None, cache_only: bool | None = None,
                   respond: Responder | None = None, candidate: Candidate | None = None) -> dict[str, Any]:
    cache_only = (os.getenv("LLM_MODE", "cache_only") == "cache_only") if cache_only is None else cache_only
    champion = load_champion()
    if not champion:
        return {"passed": False, "reason": "no champion baseline (data/eval/gate/champion.json); run make eval-record"}
    champ_h: dict[str, str] = champion["components"]
    cand = candidate or repo_candidate(overrides)
    store = load_responses()
    respond = respond or stored_responder(store, live=not cache_only)
    champ_cand = Candidate({k: Component(k, v, cand.components[k].body if k in cand.components and
                                         cand.components[k].hash == v else (v if k == "model:extract" else None))
                            for k, v in champ_h.items()})
    cases = load_cases()
    changed = {k: {"champion": champ_h.get(k), "challenger": v} for k, v in cand.hashes().items() if champ_h.get(k) != v}
    t = trials.open_trial(db, hypothesis="CI promotion gate: " + (", ".join(sorted(changed)) or "no component change"),
                          config={"components": cand.hashes(), "changed": sorted(changed)}, author="ci")
    report: dict[str, Any] = {"trial_id": t.id, "changed": changed, "cache_only": cache_only, "metrics": {}}
    reasons: list[str] = []

    # L1/L2/L4 on the affected reader cases
    hit = affected(champ_h, cand, cases)
    report["affected_cases"] = [c["id"] for c in hit]
    if hit:
        base = await evaluate(champ_cand, hit, stored_responder(store, live=False))
        chal = await evaluate(cand, hit, respond)
        report["champion_misses"], report["misses"] = base["misses"], chal["misses"]
        if base["misses"]:
            reasons.append(f"champion responses missing for {base['misses']} (corrupt fixtures)")
        if chal["misses"]:
            reasons.append(f"challenger not evaluable offline: {len(chal['misses'])} cache misses "
                           f"({', '.join(chal['misses'])}); record it with `make eval-record` (live, spends)")
        else:
            for m in METRICS:
                cv = [base["per_case"][c["id"]][m] for c in hit]
                xv = [chal["per_case"][c["id"]][m] for c in hit]
                trials.decide(db, t, metric=m, champion=cv, challenger=xv, mode="non_inferior", margin=MARGIN)
                report["metrics"][m] = {"champion": t.champion, "challenger": t.challenger, "decision": t.decision}
                if t.decision != "promoted":
                    reasons.append(f"{m}: {t.reason} (champion {t.champion['mean']}, challenger CI "
                                   f"{t.challenger['ci']})")
        report["per_case"] = chal["per_case"]

    # L3 trajectories
    traj = trajectory_scores(cand, store)
    report["trajectories"] = traj
    for sid, v in traj.items():
        if v.get("miss"):
            reasons.append(f"trajectory {sid}: agent changed and no recorded runs (cache miss)")
        elif v["score"] < TRAJECTORY_MIN or not v["enough_runs"]:
            reasons.append(f"trajectory {sid}: score {v['score']} over {v['runs']} runs")

    # rules: NDCG on the gold labels must not regress
    if "rules:materiality" in changed:
        champ_rules = _champion_rules()
        new = ndcg_for(cand.components["rules:materiality"].body, cases)
        old = ndcg_for(champ_rules, cases) if champ_rules else champion.get("ndcg_at_5")
        report["metrics"]["ndcg_at_5"] = {"champion": old, "challenger": new}
        if old is not None and new < old - 1e-9:
            reasons.append(f"ndcg_at_5 {new} < champion {old}")

    passed = not reasons
    t.decision, t.decided_by = ("promoted" if passed else "rejected"), "code"
    t.metric = "gate:L1-L4"
    t.reason = "; ".join(reasons) if reasons else ("no component change" if not changed else
                                                    "no metric shown worse than the champion")
    db.flush()
    report.update({"passed": passed, "reasons": reasons})
    return report


def _champion_rules() -> dict[str, Any] | None:
    p = GATE_DIR / "champion_rules.json"
    return json.loads(p.read_text()) if p.exists() else None


# ---- recording ---------------------------------------------------------------------------------------------------


async def record(*, source: str = "reference", overrides: dict[str, Any] | None = None,
                 probes: bool = False) -> dict[str, Any]:
    """Make the current candidate the champion and freeze its responses.

    ``source="reference"`` writes each case's hand-written reference output and each scenario's reference runs
    (offline, $0, labelled as such). ``source="live"`` calls the gateway (spends; needs LLM_MODE=live)."""
    cand = repo_candidate(overrides)
    store = load_responses()
    n = 0
    cases = load_cases()
    if probes and source == "live":
        from services.evals.probes import aliases

        cases = cases + [dict(c, id=f"{c['id']}__blind", documents=quality.blind(c["documents"], aliases(c)))
                         for c in cases]
    for c in cases:
        comp = cand.components[f"prompt:{reader_for(c)}"]
        key = response_key(comp.hash, cand.model(), c["id"])
        if source == "reference":
            content = json.dumps(c["reference"], sort_keys=True)
        else:
            content = await gateway_response(cand, c)
            if content is None:
                continue
        store[key] = {"key": key, "case": c["id"], "component": comp.name, "hash": comp.hash, "model": cand.model(),
                      "source": source, "content": content}
        n += 1
    for s in load_scenarios():
        comp = cand.components.get(f"agent:{s['agent']}")
        if comp is None:
            continue
        key = response_key(comp.hash, "trajectory", s["id"])
        store[key] = {"key": key, "case": s["id"], "component": comp.name, "hash": comp.hash, "model": "trajectory",
                      "source": source, "content": json.dumps(s["reference_runs"])}
    save_responses(store)
    champ = {"components": cand.hashes(), "source": source, "ndcg_at_5": ndcg_for(
        cand.components["rules:materiality"].body, load_cases())}
    (GATE_DIR / "champion.json").write_text(json.dumps(champ, indent=1, sort_keys=True) + "\n")
    (GATE_DIR / "champion_rules.json").write_text(json.dumps(cand.components["rules:materiality"].body, indent=1) + "\n")
    return {"recorded": n, "champion": champ}
