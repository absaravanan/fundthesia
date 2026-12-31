"""LLM-rated scoring inputs, code scoring (review §3.4 / §7 #4).

The ``insights.rate`` step asks the cheap model to rate each verified draft on a fixed 0–3 rubric
(``materiality``, ``novelty``, ``investment_relevance``, ``ai_team_relevance``, each with a one-line reason).
The model never produces a score or a tier. Code combines the ratings with the deterministic features
(source tier, corroboration, embedding novelty, exposure) using the weights in ``rules/scoring.json``:

    M = materiality / 3
    N = blend(novelty / 3, embedding novelty)              # rated alone when the embedding novelty is unknown
    R = max(investment_relevance / 3, ai_team_relevance / 3, exposure weight)
    A = authority[source_tier]                              # left out when the source tier is unknown
    C = min(corroboration, corroboration_cap) / corroboration_cap
    score = Σ w_i · x_i / Σ w_i   (over the inputs that are present)

The score moves the materiality-table tier by at most ``max_steps`` (one) step: up when
``score >= promote_at`` and the materiality rating is at least ``promote_min_materiality`` (never above
``promote_max_tier``), down when ``score < demote_below`` and the materiality rating is at most
``demote_max_materiality``. Without ratings (abstain, cache-only miss, rating switched off) the tier is the
materiality table's tier, exactly as before.

:func:`precision_at_k` / :func:`compare_tiers` report precision@k of the tiers with and without ratings
against the gold labels, so the weights can be checked before they are trusted.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

RUBRIC = ("materiality", "novelty", "investment_relevance", "ai_team_relevance")
TIERS = ("critical", "high", "medium", "low")  # most to least important
TIER_RANK = {t: i for i, t in enumerate(TIERS)}
FORMULA_VERSION = "rated-linear/v1"

DEFAULT_SCORING: dict[str, Any] = {
    "weights": {"materiality": 0.35, "novelty": 0.2, "relevance": 0.25, "authority": 0.1, "corroboration": 0.1},
    "authority": {"filing": 1.0, "official": 0.9, "staff": 0.6, "press": 0.5, "social": 0.3},
    "exposure": {"holding": 1.0, "theme": 0.67},
    "novelty_blend": {"rated": 0.5, "embedding": 0.5},
    "corroboration_cap": 3,
    "promote_at": 0.75, "promote_min_materiality": 2, "promote_max_tier": "high",
    "demote_below": 0.3, "demote_max_materiality": 1, "max_steps": 1,
}


# ---------------------------------------------------------------------------
# Rating schema (what the model may return)
# ---------------------------------------------------------------------------


class Rating(BaseModel):
    model_config = ConfigDict(extra="forbid")
    score: int = Field(ge=0, le=3)
    reason: str = Field(default="", max_length=240)


class InsightRating(BaseModel):
    model_config = ConfigDict(extra="forbid")
    materiality: Rating
    novelty: Rating
    investment_relevance: Rating
    ai_team_relevance: Rating


def ratings_from(parsed: InsightRating) -> dict[str, dict[str, Any]]:
    return {k: {"score": getattr(parsed, k).score, "reason": getattr(parsed, k).reason} for k in RUBRIC}


def complete(ratings: Any) -> bool:
    return isinstance(ratings, dict) and all(
        isinstance(ratings.get(k), dict) and type(ratings[k].get("score")) is int and 0 <= ratings[k]["score"] <= 3
        for k in RUBRIC)


# ---------------------------------------------------------------------------
# Inputs for the rating call
# ---------------------------------------------------------------------------


def recent_similar_claims(db, text: str, as_of, *, namespace: str, story_id: str | None = None, k: int = 5,
                          days: int = 90, max_candidates: int = 1000) -> list[dict[str, Any]]:
    """The ``k`` most similar insight claims retained at ``as_of`` in the last ``days`` (same namespace).

    Read as of the clock (``retained.at``), so a replay sees what the live run saw. Empty when there is no history
    or the corpus is too large to compare honestly."""
    from db.insight_models import Insight
    from services.features import embeddings
    from services.insights.retained import at as retained_at

    rows = list(db.scalars(select(Insight).where(Insight.namespace == namespace).order_by(Insight.id)
                           .limit(max_candidates + 1)))
    if len(rows) > max_candidates:
        return []
    prior: dict[str, Any] = {}
    from services.workflow.clock import CURRENT_CLOCK, parse_dt
    clock = CURRENT_CLOCK.get()
    for current in rows:
        if clock is not None and clock.mode == "retrospective":
            # Newly generated retrospective findings have observation history dated today.
            # Only this isolated namespace's decisions made for an eligible publication cutoff are context.
            decision_at = parse_dt((((current.features or {}).get("research_decision") or {}).get("call") or {}).get("as_of"))
            row = current if decision_at is not None and decision_at <= as_of else None
        else:
            row = retained_at(current, as_of)
        if row is None or row.namespace != namespace or row.status not in ("published", "verified", "caveated"):
            continue
        if row.available_at is None or not as_of - timedelta(days=days) <= row.available_at <= as_of:
            continue
        prior.setdefault(row.claim, row)  # identical claims are one comparison
    if not prior or not (text or "").strip():
        return []
    claims = list(prior)
    cohort = embeddings.embed_batch([text, *claims])
    scored = sorted(((embeddings.cosine(cohort.vectors[0], v), c) for v, c in zip(cohort.vectors[1:], claims)),
                    key=lambda x: (-x[0], x[1]))
    out = []
    for sim, claim in scored[:k]:
        row = prior[claim]
        out.append({"claim": claim[:400], "type": getattr(row, "type", None), "similarity": round(sim, 3),
                    "same_story": bool(story_id and getattr(row, "story_id", None) == story_id)})
    return out


def rating_inputs(draft: dict[str, Any], similar: list[dict[str, Any]], audiences: list[dict[str, Any]]) -> dict:
    """Date-free inputs (the gateway caches on the rendered prompt). Quotes are untrusted source text."""
    quotes = [c.get("quote") or "" for c in draft.get("citations") or [] if c.get("status") == "ok"][:4]
    return {"insight": {"claim": draft.get("claim") or "", "type": draft.get("type"),
                        "entities": list(draft.get("entities") or [])[:8], "themes": list(draft.get("themes") or [])[:6],
                        "quotes": [q[:400] for q in quotes]},
            "recent_similar_claims": similar,
            "audiences": audiences}


def audience_context(audiences: list[dict[str, Any]]) -> list[dict[str, Any]]:
    keep = ("id", "name", "label", "description", "focus")
    return [{k: a[k] for k in keep if a.get(k)} for a in audiences or [] if isinstance(a, dict) and a.get("id")]


# ---------------------------------------------------------------------------
# Code scoring
# ---------------------------------------------------------------------------


def scoring_config(body: dict[str, Any] | None) -> dict[str, Any]:
    table = ((body or {}).get("table") or {}) if body else {}
    return {**DEFAULT_SCORING, **{k: v for k, v in table.items() if k in DEFAULT_SCORING}}


def score(features: dict[str, Any], ratings: dict[str, Any] | None, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The documented linear formula; ``None`` when the ratings are absent or incomplete."""
    if not complete(ratings):
        return None
    r = {k: ratings[k]["score"] / 3 for k in RUBRIC}
    blend = cfg["novelty_blend"]
    emb = features.get("novelty")
    if isinstance(emb, (int, float)) and not isinstance(emb, bool):
        wr, we = float(blend.get("rated", 0.5)), float(blend.get("embedding", 0.5))
        novelty = (wr * r["novelty"] + we * float(emb)) / (wr + we) if wr + we else r["novelty"]
    else:
        novelty = r["novelty"]
    exposure_w = float(cfg["exposure"].get(features.get("exposure") or "", 0.0))
    inputs: dict[str, float | None] = {
        "materiality": r["materiality"],
        "novelty": novelty,
        "relevance": max(r["investment_relevance"], r["ai_team_relevance"], exposure_w),
        "authority": cfg["authority"].get(features.get("source_tier")) if features.get("source_tier") else None,
        "corroboration": None,
    }
    corr = features.get("corroboration")
    cap = max(int(cfg.get("corroboration_cap") or 1), 1)
    if isinstance(corr, (int, float)) and not isinstance(corr, bool):
        inputs["corroboration"] = min(float(corr), cap) / cap
    weights = cfg["weights"]
    used = {k: float(v) for k, v in inputs.items() if v is not None and float(weights.get(k, 0)) > 0}
    total = sum(float(weights[k]) for k in used)
    value = sum(float(weights[k]) * v for k, v in used.items()) / total if total else 0.0
    return {"score": round(value, 4), "inputs": {k: (round(v, 4) if v is not None else None) for k, v in inputs.items()},
            "formula": FORMULA_VERSION}


def adjust_tier(base: str, features: dict[str, Any], ratings: dict[str, Any] | None,
                cfg: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """Return (tier, trace). Without ratings the base tier is returned unchanged and the trace is ``None``."""
    s = score(features, ratings, cfg)
    if s is None or base not in TIER_RANK:
        return base, None
    mat = ratings["materiality"]["score"]
    steps = max(int(cfg.get("max_steps", 1)), 0)
    rank = TIER_RANK[base]
    move = "kept"
    if s["score"] >= float(cfg["promote_at"]) and mat >= int(cfg["promote_min_materiality"]):
        ceiling = TIER_RANK.get(cfg.get("promote_max_tier") or "high", 1)
        new = max(rank - steps, ceiling)
        if new < rank:
            rank, move = new, "raised"
    elif s["score"] < float(cfg["demote_below"]) and mat <= int(cfg["demote_max_materiality"]):
        new = min(rank + steps, len(TIERS) - 1)
        if new > rank:
            rank, move = new, "lowered"
    tier = TIERS[rank]
    return tier, {**s, "base_tier": base, "tier": tier, "move": move,
                  "ratings": {k: dict(ratings[k]) for k in RUBRIC}}


# ---------------------------------------------------------------------------
# Validation: precision@k of tiers with and without ratings against gold labels
# ---------------------------------------------------------------------------


def _ranked(rows: list[dict[str, Any]], tier_key: str) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: (TIER_RANK.get(r.get(tier_key) or "", 9), -(r.get("score") or 0.0),
                                       -(r.get("corroboration") or 0), str(r.get("story_id"))))


def precision_at_k(rows: list[dict[str, Any]], gold: dict[str, str], ks: tuple[int, ...] = (5, 10, 20),
                   material: frozenset[str] = frozenset({"critical", "high"})) -> dict[str, Any]:
    """``rows``: ``{story_id, base_tier, rated_tier, score?, corroboration?}``; ``gold``: story_id → gold label.

    Only labelled rows count. Items are ranked by tier, then score, then corroboration; precision@k is the share
    of the top k whose gold label is material. Also reports the precision of the alert set (tier critical/high)."""
    labelled = [r for r in rows if r.get("story_id") in gold]
    out: dict[str, Any] = {"labelled": len(labelled), "rated": sum(1 for r in labelled if r.get("rated")),
                           "without_ratings": {}, "with_ratings": {}}
    for name, key in (("without_ratings", "base_tier"), ("with_ratings", "rated_tier")):
        ranked = _ranked(labelled, key)
        for k in ks:
            top = ranked[:k]
            out[name][f"p@{k}"] = round(sum(gold[r["story_id"]] in material for r in top) / len(top), 4) if top else None
        alerts = [r for r in labelled if r.get(key) in material]
        out[name]["alert_precision"] = (round(sum(gold[r["story_id"]] in material for r in alerts) / len(alerts), 4)
                                        if alerts else None)
        out[name]["alerts"] = len(alerts)
    out["changed_tiers"] = sum(1 for r in labelled if r.get("base_tier") != r.get("rated_tier"))
    return out


def compare_tiers(db, *, materiality: dict[str, Any], scoring: dict[str, Any] | None, audience: str,
                  pack: str = "frontier", namespace: str | None = None, ks: tuple[int, ...] = (5, 10, 20)) -> dict:
    """Recompute both tiers for the latest insight per story from its stored features (so new weights can be
    tried offline), then compare against gold labels for ``audience`` (human raters before the jury)."""
    from db.eval_models import GoldLabel
    from db.insight_models import Insight
    from services.insights import rules as rules_mod

    gold: dict[str, str] = {}
    for g in db.execute(select(GoldLabel).where(GoldLabel.pack == pack, GoldLabel.audience == audience,
                                                GoldLabel.story_id.is_not(None))
                        .order_by(GoldLabel.rater.startswith("jury:"), GoldLabel.created_at)).scalars():
        gold.setdefault(g.story_id, g.label)
    q = select(Insight).where(Insight.pack == pack, Insight.change_kind != "retraction")
    if namespace:
        q = q.where(Insight.namespace == namespace)
    latest: dict[str, Any] = {}
    for ins in db.execute(q.order_by(Insight.story_id, Insight.revision)).scalars():
        latest[ins.story_id] = ins
    cfg = scoring_config(scoring)
    rows = []
    for sid, ins in latest.items():
        f = dict(ins.features or {})
        base = rules_mod.evaluate(materiality, f).first.get("tier") or "low"
        ratings = (f.get("rating") or {}).get("ratings")
        rated, trace = adjust_tier(base, f, ratings, cfg)
        rows.append({"story_id": sid, "base_tier": base, "rated_tier": rated, "rated": trace is not None,
                     "score": (trace or {}).get("score"), "corroboration": f.get("corroboration")})
    return {"audience": audience, **precision_at_k(rows, gold, ks)}
