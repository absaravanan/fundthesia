"""Ranking metrics against hand labels and baselines; rule sensitivity (Kendall τ); tier-vs-proxy correlation."""

from __future__ import annotations

import copy
import math
from collections.abc import Callable, Sequence
from typing import Any

from services.features import operators as op
from services.insights import rules as rules_mod

GAIN = {"critical": 3, "high": 2, "medium": 1, "low": 0, "irrelevant": 0}
TIER_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def precision_at_k(ranked: Sequence[str], relevant: set[str], k: int = 10) -> float:
    top = list(ranked)[:k]
    return round(sum(1 for x in top if x in relevant) / max(len(top), 1), 4)


def ndcg_at_k(ranked: Sequence[str], gains: dict[str, int], k: int = 10) -> float:
    dcg = sum(gains.get(x, 0) / math.log2(i + 2) for i, x in enumerate(list(ranked)[:k]))
    ideal = sorted(gains.values(), reverse=True)[:k]
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    return round(dcg / idcg, 4) if idcg else 0.0


def rank_by_rules(items: list[dict[str, Any]], materiality: dict[str, Any]) -> list[str]:
    scored = []
    for it in items:
        tier = rules_mod.evaluate(materiality, it["features"], engine="python").first.get("tier", "low")
        f = it["features"]
        scored.append((TIER_RANK.get(tier, 9), -f.get("corroboration", 0), -f.get("novelty", 0), it["id"]))
    return [s[-1] for s in sorted(scored)]


def baselines(items: list[dict[str, Any]], seed_sim: Callable[[dict], float] | None = None) -> dict[str, list[str]]:
    out = {"recency": [i["id"] for i in sorted(items, key=lambda i: i.get("available_at", ""), reverse=True)],
           "engagement": [i["id"] for i in sorted(items, key=lambda i: -(i.get("engagement") or 0))]}
    if seed_sim:
        out["seed_similarity"] = [i["id"] for i in sorted(items, key=lambda i: -seed_sim(i))]
    return out


def sensitivity(items: list[dict[str, Any]], materiality: dict[str, Any], *, top: int = 20) -> list[dict[str, Any]]:
    """Move each row's numeric boundary one notch either way; Kendall τ of the top-N against the base ranking."""
    base = rank_by_rules(items, materiality)[:top]
    out = []
    for i, row in enumerate(materiality["table"]["rows"]):
        for col, expr in row.get("when", {}).items():
            for delta in (-0.1, 0.1):
                if not isinstance(expr, str) or not expr.strip().startswith((">=", "<=", ">", "<")):
                    continue
                op_, num = expr.strip().split(None, 1) if " " in expr.strip() else (expr[:2], expr[2:])
                try:
                    new_val = round(float(num) + delta * (1 if float(num) < 1 else 1), 3)
                except ValueError:
                    continue
                m2 = copy.deepcopy(materiality)
                m2["table"]["rows"][i]["when"][col] = f"{op_} {new_val}"
                tau = op.kendall_tau(base, rank_by_rules(items, m2)[:top])
                out.append({"row": row["id"], "column": col, "from": expr, "to": f"{op_} {new_val}", "kendall_tau": tau,
                            "sensitive": tau < 0.8})
    return out


def tier_vs_proxy(tiers: Sequence[str], proxy: Sequence[float]) -> dict[str, float]:
    ranks = [3 - TIER_RANK.get(t, 3) for t in tiers]
    rho = op.spearman(ranks, proxy) if len(set(ranks)) > 1 else 0.0
    hi = [p for t, p in zip(tiers, proxy) if t in ("critical", "high")]
    lo = [p for t, p in zip(tiers, proxy) if t not in ("critical", "high")]
    perm = op.permutation_test(hi, lo) if hi and lo else {"diff": None, "p_value": None}
    return {"spearman": rho, **perm}
