"""Baselines and proxy validations for ``make eval`` (ARCHITECTURE §8.3–8.10, plan M8 "ground truth").

Every function returns a dict; when the data it needs is user-gated (hand labels, BIT reaction dates, a backfill)
the value is ``None`` with a ``reason`` instead of a made-up number.

* engagement baseline (item metrics: stars, likes, downloads, … in ``items.meta`` / ``items.std``)
* seed-corpus similarity baseline (embedding similarity to ``data/eval/seed_corpus.jsonl``)
* event study: |AR| over [0, +1] by tier with a permutation test, and against random non-event days per ticker
* entity-resolution F1 on a gold file (``data/eval/er_gold.json``), fixture fallback clearly labelled
* time-to-BIT (``data/eval/bit_reactions.csv``): our first alert vs BIT's first public reaction date
* calibration / held-out event sets (``data/eval/event_sets.json``) with the recall probe
* debate lift: debate vs single pass on settled forecasts → a trial row and a config DRAFT for ``debate_inline``
"""

from __future__ import annotations

import csv
import json
import random
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

import settings
from db.insight_models import Alert, DecisionLog, Insight, StoryItem
from db.platform_models import SourceItem
from services.evals import ranking, trials
from services.features import operators as op

EVAL_DIR = settings.BACKEND / "data" / "eval"
ENGAGEMENT_KEYS = ("engagement", "stars", "stargazers", "likes", "like_count", "retweets", "retweet_count",
                   "reposts", "downloads", "upvotes", "points", "views", "view_count", "replies", "comments")
MIN_DEBATE_N = 20


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def item_engagement(it: SourceItem) -> float | None:
    vals = []
    for src in (it.meta or {}, (it.std or {}) if isinstance(it.std, dict) else {},
                (it.meta or {}).get("metrics") or {}, ((it.std or {}) if isinstance(it.std, dict) else {}).get("metrics") or {}):
        for k in ENGAGEMENT_KEYS:
            x = _num(src.get(k)) if isinstance(src, dict) else None
            if x is not None:
                vals.append(x)
    return sum(vals) if vals else None


def story_items(db, story_ids: list[str]) -> dict[str, list[SourceItem]]:
    out: dict[str, list[SourceItem]] = {s: [] for s in story_ids}
    if not story_ids:
        return out
    rows = db.execute(select(StoryItem.story_id, SourceItem).join(SourceItem, SourceItem.item_id == StoryItem.item_id)
                      .where(StoryItem.story_id.in_(story_ids))).all()
    for sid, it in rows:
        out[sid].append(it)
    return out


def attach_engagement(db, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Set ``engagement`` on ranking items (by story id) from their member items' metrics; report coverage."""
    members = story_items(db, [i["id"] for i in items])
    covered = 0
    for i in items:
        vals = [v for v in (item_engagement(x) for x in members.get(i["id"], [])) if v is not None]
        i["engagement"] = max(vals) if vals else None
        covered += bool(vals)
    return {"covered": covered, "n": len(items)}


def load_seed_corpus() -> list[str]:
    p = EVAL_DIR / "seed_corpus.jsonl"
    if not p.exists():
        return []
    return [json.loads(line)["text"] for line in p.read_text().splitlines() if line.strip()]


def seed_similarity_fn(db, items: list[dict[str, Any]]):
    """``seed_sim(item) -> float``: max cosine of the story text to the seed corpus (what the client cares about)."""
    from services.features import embeddings

    corpus = load_seed_corpus()
    if not corpus:
        return None
    seeds = embeddings.embed(corpus)
    members = story_items(db, [i["id"] for i in items])
    texts = {i["id"]: " ".join(f"{m.title or ''} {(m.text or '')[:800]}" for m in members.get(i["id"], [])[:3])
             for i in items}
    vecs = dict(zip(texts, embeddings.embed(list(texts.values())))) if texts else {}

    def sim(item: dict[str, Any]) -> float:
        v = vecs.get(item["id"])
        return max(embeddings.cosine(v, s) for s in seeds) if v is not None else 0.0

    return sim


def ranking_baselines(db, labelled: list[dict[str, Any]], gains: dict[str, int], relevant: set[str]) -> dict[str, Any]:
    cov = attach_engagement(db, labelled)
    out: dict[str, Any] = {}
    sim = seed_similarity_fn(db, labelled)
    ranked = ranking.baselines(labelled, seed_sim=sim)
    for k, v in ranked.items():
        if k == "engagement" and not cov["covered"]:
            out[k] = {"ndcg_at_10": None, "precision_at_10": None, "reason": "no item engagement metrics in the DB"}
            continue
        out[k] = {"ndcg_at_10": ranking.ndcg_at_k(v, gains), "precision_at_10": ranking.precision_at_k(v, relevant)}
    if sim is None:
        out["seed_similarity"] = {"ndcg_at_10": None, "precision_at_10": None,
                                  "reason": "data/eval/seed_corpus.jsonl missing"}
    out["engagement_coverage"] = cov
    return out


# ---- event study / tier vs proxy ---------------------------------------------------------------------------------


def _abs_ar(db, ticker: str, day: datetime, as_of: datetime) -> float | None:
    from services.agents_v2.tools.market import benchmark_for
    from services.features.prices import closes

    start = (day - timedelta(days=300)).date()
    s, b = closes(db, ticker, as_of, start=start), closes(db, benchmark_for(ticker), as_of, start=start)
    if not s or not b:
        return None
    ar = op.abnormal_return(s, b, day.date(), (0, 1))
    return None if ar.get("abstain") else abs(ar["car"])


def event_study(db, insights: list[Insight], *, as_of: datetime | None = None, n_random: int = 20,
                seed: int = 3) -> dict[str, Any]:
    """|AR| over [0, +1] for each insight's first exposed ticker. Tier-vs-proxy Spearman + permutation test (high
    tiers vs the rest), and events vs random non-event days of the same tickers (permutation test)."""
    as_of = as_of or datetime.now(timezone.utc)
    tiers, proxy, random_days = [], [], []
    rng = random.Random(seed)
    for ins in insights:
        tick = next((p.get("ticker") for p in (ins.exposure_paths or []) if p.get("ticker")),
                    (ins.forecast or {}).get("ticker"))
        if not tick or not ins.available_at:
            continue
        a = _abs_ar(db, tick, ins.available_at, as_of)
        if a is None:
            continue
        tiers.append(ins.tier or "low")
        proxy.append(a)
        for _ in range(max(1, n_random // max(len(insights), 1))):
            d = ins.available_at - timedelta(days=rng.randint(15, 200))
            r = _abs_ar(db, tick, d, as_of)
            if r is not None:
                random_days.append(r)
    if len(proxy) < 3:
        return {"n": len(proxy), "spearman": None, "p_value": None,
                "reason": "fewer than 3 insights with an exposed ticker and visible prices (needs a backfill)"}
    out = {"n": len(proxy), **ranking.tier_vs_proxy(tiers, proxy), "mean_abs_ar": round(statistics.mean(proxy), 6)}
    if random_days:
        out["vs_random_days"] = {"n_random": len(random_days), **op.permutation_test(proxy, random_days)}
    return out


# ---- entity resolution -------------------------------------------------------------------------------------------


def er_f1(path: Path | None = None) -> dict[str, Any]:
    from services.kg import resolve

    path = path or EVAL_DIR / "er_gold.json"
    if path.exists():
        g = json.loads(path.read_text())
        records, gold, source = g["records"], {tuple(sorted(p)) for p in g["same"]}, str(path.name)
    else:
        from services.kg.er_fixture import FIXTURE, GOLD_SAME

        records, gold, source = FIXTURE, {tuple(sorted(p)) for p in GOLD_SAME}, "FIXTURE (unit-test pairs, not a gold set)"
    recs = [resolve.PersonRecord(id=i, name=n, orgs=o, coauthors=c, handles=h, strong=s, declared=d)
            for i, n, o, c, h, s, d in records]
    auto = {tuple(sorted((p.a, p.b))) for p in resolve.propose(recs) if p.decision == "same"}
    res = resolve.pairwise_f1(auto, gold)
    return {"f1": res["f1"], "detail": res, "source": source, "n_records": len(recs), "fixture": not path.exists()}


# ---- events: time-to-BIT, event sets, recall probe -----------------------------------------------------------------


def _match_alert(db, ev: dict[str, Any]) -> tuple[Alert | None, Insight | None]:
    """First sent alert whose insight matches the event (explicit insight_id, else entity + keyword, after the
    event date minus 2 days)."""
    since = _dt(ev["event_date"]) - timedelta(days=2)
    q = select(Alert, Insight).join(Insight, Insight.id == Alert.insight_id).where(Alert.created_at >= since)
    if ev.get("insight_id"):
        q = q.where(Insight.id == ev["insight_id"])
    kws = [k.strip().lower() for k in (ev.get("keywords") or "").replace(";", ",").split(",") if k.strip()]
    for a, i in db.execute(q.order_by(Alert.created_at)).all():
        if ev.get("insight_id"):
            return a, i
        ents_ok = not ev.get("entity") or ev["entity"] in (i.entities or [])
        kw_ok = not kws or any(k in (i.claim or "").lower() for k in kws)
        if ents_ok and kw_ok:
            return a, i
    return None, None


def _dt(s: str | datetime) -> datetime:
    if isinstance(s, datetime):
        return s if s.tzinfo else s.replace(tzinfo=timezone.utc)
    d = datetime.fromisoformat(str(s).strip())
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def load_bit_reactions(path: Path | None = None) -> list[dict[str, Any]]:
    """CSV columns: event_id, description, entity, keywords, event_date, bit_reaction_date, source_url[, insight_id]."""
    path = path or EVAL_DIR / "bit_reactions.csv"
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return [r for r in csv.DictReader(f) if r.get("event_id") and r.get("bit_reaction_date")
                and not r["event_id"].startswith("#")]


def time_to_bit(db, events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Per event: first available item of the matching story → our alert → BIT's first public reaction.
    ``lead_days`` = BIT reaction − our alert (positive = we were earlier). BIT's public date is an upper bound on
    when BIT knew internally."""
    events = load_bit_reactions() if events is None else events
    if not events:
        return {"n_events": 0, "median_lead_days": None,
                "reason": "data/eval/bit_reactions.csv has no rows (user-gated: BIT reaction dates)"}
    rows = []
    for ev in events:
        a, ins = _match_alert(db, ev)
        bit = _dt(ev["bit_reaction_date"])
        if a is None:
            rows.append({"event_id": ev["event_id"], "caught": False})
            continue
        first_item = None
        members = story_items(db, [ins.story_id]).get(ins.story_id, [])
        avail = [m.available_at for m in members if m.available_at]
        first_item = min(avail) if avail else ins.available_at
        rows.append({"event_id": ev["event_id"], "caught": True, "alert_at": a.created_at.isoformat(),
                     "first_item_at": first_item.isoformat() if first_item else None,
                     "item_to_alert_h": round((a.created_at - first_item).total_seconds() / 3600, 2) if first_item else None,
                     "bit_reaction": bit.date().isoformat(),
                     "lead_days": round((bit - a.created_at).total_seconds() / 86400, 2)})
    leads = [r["lead_days"] for r in rows if r["caught"]]
    return {"n_events": len(events), "caught": len(leads),
            "median_lead_days": round(statistics.median(leads), 2) if leads else None,
            "events": rows, "caveat": "BIT's public date is an upper bound on when BIT knew internally"}


def load_event_sets(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or EVAL_DIR / "event_sets.json"
    return json.loads(path.read_text())["events"] if path.exists() else []


def _probe_prompt():
    from services.llm.prompts import inline

    return inline("recall_probe", "Answer from memory only. If you do not know, say so. Reply with JSON "
                  '{"knows": true|false, "answer": "..."}.', "{{question}}")


async def recall_probe(events: list[dict[str, Any]], *, profiles: tuple[str, ...] = ("extract", "triage", "judge_a")
                       ) -> dict[str, Any]:
    """Ask each pipeline model, with no context, about each held-out event. Any model that knows the outcome (or
    whose stated cutoff is after the event) moves the event to calibration. Cache misses are reported."""
    from services.evals.replay import MODEL_CUTOFFS
    from services.llm import gateway
    from services.llm.gateway import resolve_for

    out_events, misses = [], 0
    for ev in events:
        ev = dict(ev)
        reasons = []
        if ev.get("set", "held_out") == "held_out":
            for prof in profiles:
                try:
                    model = resolve_for(prof).model
                except Exception:  # noqa: BLE001 - unknown profile in this deployment
                    model = None
                cutoff = MODEL_CUTOFFS.get(model or "")
                if cutoff and _dt(cutoff) >= _dt(ev["date"]):
                    reasons.append(f"{model} cutoff {cutoff} after event")
                    continue
                res = await gateway.call(prof, _probe_prompt(), {"question": ev.get("question") or ev["description"]},
                                         ref={"workflow": "eval", "step": "recall_probe", "unit": ev["id"]})
                if not res:
                    misses += 1
                    continue
                try:
                    if gateway.parse_json(res.content).get("knows"):
                        reasons.append(f"{res.model} knows the outcome")
                except Exception:  # noqa: BLE001
                    pass
            if reasons:
                ev["set"], ev["moved_by_probe"] = "calibration", reasons
        out_events.append(ev)
    held = [e for e in out_events if e.get("set") == "held_out"]
    return {"events": out_events, "held_out": len(held), "calibration": len(out_events) - len(held),
            "probe_misses": misses}


def event_recall(db, events: list[dict[str, Any]]) -> dict[str, Any]:
    """Held-out events caught by an alert in the replay/live window (calibration events are never reported as
    accuracy)."""
    held = [e for e in events if e.get("set") == "held_out"]
    if not held:
        return {"held_out": 0, "recall": None, "reason": "no held-out events after the recall probe"}
    caught = [e["id"] for e in held if _match_alert(db, {"event_date": e["date"], "entity": e.get("entity"),
                                                         "keywords": e.get("keywords", "")})[0]]
    return {"held_out": len(held), "caught": len(caught), "recall": round(len(caught) / len(held), 4),
            "caught_ids": caught}


# ---- debate lift -------------------------------------------------------------------------------------------------


def debate_lift(db, *, product: str = "frontier.events", pack: str = "frontier", write_draft: bool = True
                ) -> dict[str, Any]:
    """Paired comparison on insights that have BOTH a settled single-pass forecast and a settled debate (judge)
    forecast: per-insight score 1 − (p − hit)². The verdict comes from ``trials.decide`` (debate must beat single
    pass by its bootstrap CI). The result is a trial row and a config DRAFT of the product preset with
    ``debate_inline`` set accordingly — never a live config change."""
    from db.workflow_models import WorkflowRun

    rows = db.execute(select(DecisionLog).where(DecisionLog.settled_at.is_not(None),
                                                DecisionLog.source.in_(("single", "judge")))).scalars().all()
    by: dict[str, dict[str, DecisionLog]] = {}
    for d in rows:
        o = d.outcome or {}
        if o.get("abstain") or "hit" not in o or d.p is None:
            continue
        by.setdefault(d.insight_id, {})[d.source] = d
    pairs = []
    for iid, v in by.items():
        if "single" in v and "judge" in v:
            ins = db.get(Insight, iid)
            run = db.get(WorkflowRun, ins.run_id) if ins and ins.run_id else None
            if run is not None and product not in (run.preset or ""):
                continue
            pairs.append(tuple(1 - (v[s].p - int(bool(v[s].outcome["hit"]))) ** 2 for s in ("single", "judge")))
    out: dict[str, Any] = {"product": product, "n_pairs": len(pairs)}
    if len(pairs) < MIN_DEBATE_N:
        out.update({"decision": None, "reason": f"{len(pairs)} paired settled forecasts < {MIN_DEBATE_N}"})
        return out
    single, judge = [p[0] for p in pairs], [p[1] for p in pairs]
    t = trials.open_trial(db, hypothesis=f"debate improves forecasts for {product}",
                          config={"kind": "debate_lift", "product": product, "n": len(pairs)}, author="eval")
    trials.decide(db, t, metric="1-brier (paired)", champion=single, challenger=judge)
    enabled = t.decision == "promoted"
    out.update({"single_mean": t.champion["mean"], "debate_mean": t.challenger["mean"], "ci": t.challenger["ci"],
                "decision": t.decision, "debate_enabled": enabled, "trial_id": t.id})
    if write_draft:
        out["draft"] = _debate_draft(db, pack, product, enabled, t.id)
    return out


def _debate_draft(db, pack: str, product: str, enabled: bool, trial_id: str) -> str | None:
    from services.config import store

    try:
        body = json.loads(json.dumps(store.get_active(db, pack, "preset", product).body))
    except store.ConfigNotFound:
        return None
    for s in body.get("steps", []):
        if s.get("block") == "insights.post":
            s["params"] = {**(s.get("params") or {}), "debate": True, "debate_inline": enabled}
    row = store.propose(db, pack=pack, kind="preset", key=product, body=body, author="eval:debate_lift",
                        change_note=f"debate lift trial {trial_id}: debate_inline={enabled}")
    return f"{row.pack}/preset/{row.key}@{row.version}"
