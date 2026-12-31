"""Price–performance frontier and stack profile (REVIEW_V4 I6, I7).

``model_benchmarks`` is filled from release / open_model / pricing / capability insights' type_fields and from the
OpenRouter models diff (page_diff json items); the stack profile is ``packs/frontier/stack.yaml``. ``snapshot`` draws
the Pareto frontier on the stack's primary benchmark against blended $/Mtok as of a date; ``run`` stores a
``frontier`` product and emits an alert record when a model enters the frontier or dominates a stack model."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.data_models import ModelBenchmark
from db.insight_models import Insight, Product
from db.platform_models import SourceItem
from db.types import new_id, sha256
from services.features import operators as op
from services.insights.products._common import VISIBLE, emit_alert, lab_of, stack_profile, type_fields

MODEL_TYPES = ("release", "open_model", "pricing", "capability")
PROVIDER_LAB = {"anthropic": "lab:anthropic", "openai": "lab:openai", "google": "lab:google_deepmind",
                "meta-llama": "lab:meta_ai", "x-ai": "lab:xai", "qwen": "lab:qwen", "deepseek": "lab:deepseek",
                "mistralai": "lab:mistral", "amazon": "lab:amazon_agi", "microsoft": "lab:microsoft_ai",
                "nvidia": "lab:nvidia_research", "baidu": "lab:baidu_ernie", "tencent": "lab:tencent_hunyuan"}


def _f(v: Any) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group(0)) if m else None


def _blend(usd_in: float | None, usd_out: float | None) -> float | None:
    b = stack_profile().get("blend") or {}
    return op.blended_price(usd_in, usd_out, float(b.get("input", 3)), float(b.get("output", 1)))


def _benchmarks(tf: dict[str, Any]) -> dict[str, float]:
    raw = tf.get("benchmarks") or tf.get("scores") or {}
    out: dict[str, float] = {}
    if isinstance(raw, dict):
        out = {str(k).lower(): _f(v) for k, v in raw.items() if _f(v) is not None}
    elif isinstance(raw, list):
        for r in raw:
            if isinstance(r, dict) and (r.get("name") or r.get("benchmark")) and _f(r.get("score")) is not None:
                out[str(r.get("name") or r.get("benchmark")).lower()] = _f(r.get("score"))
    if tf.get("benchmark") and _f(tf.get("score")) is not None:
        out[str(tf["benchmark"]).lower()] = _f(tf["score"])
    return out


def _prices(tf: dict[str, Any]) -> tuple[float | None, float | None, float | None]:
    usd_in = _f(tf.get("usd_in") if tf.get("usd_in") is not None else tf.get("price_in"))
    usd_out = _f(tf.get("usd_out") if tf.get("usd_out") is not None else tf.get("price_out"))
    blended = _f(tf.get("usd_per_mtok"))
    if usd_in is None and usd_out is None and blended is None and tf.get("new"):
        nums = [float(x) for x in re.findall(r"\$\s*(\d+(?:\.\d+)?)", str(tf["new"]))]
        if len(nums) >= 2:
            usd_in, usd_out = nums[0], nums[1]
        elif nums:
            blended = nums[0]
    return usd_in, usd_out, blended if blended is not None else _blend(usd_in, usd_out)


def _put(db: Session, **row: Any) -> bool:
    source = row.get("source") or ""
    if source.startswith("insight:"):
        row["insight_id"] = source.removeprefix("insight:")
    res = db.execute(insert(ModelBenchmark).values(id=new_id("mb"), **row)
                     .on_conflict_do_nothing(constraint="uq_model_benchmark").returning(ModelBenchmark.id))
    return res.scalar() is not None


def ingest_insight(db: Session, ins: Insight) -> int:
    if ins.type not in MODEL_TYPES or ins.available_at is None:
        return 0
    tf = type_fields(db, ins)
    model = tf.get("model") or tf.get("product")
    if not model:
        return 0
    usd_in, usd_out, blended = _prices(tf)
    common = {"model": str(model), "lab": lab_of(ins), "usd_in": usd_in, "usd_out": usd_out, "usd_per_mtok": blended,
              "licence": tf.get("licence") or tf.get("license"), "source": f"insight:{ins.id}",
              "source_ev": (ins.evidence_ids or [None])[0], "available_at": ins.available_at,
              "protocol": tf.get("comparison") or {}}
    n = 0
    for bench, score in _benchmarks(tf).items():
        n += _put(db, benchmark=bench, score=score, **common)
    if not n and blended is not None:
        n += _put(db, benchmark="_price", score=None, **common)
    return n


def _or_pricing(item: SourceItem) -> tuple[float | None, float | None]:
    ent = (item.meta or {}).get("entity") or {}
    p = ent.get("pricing") if isinstance(ent, dict) else None
    if not p:  # entity_changed text: "pricing: {...} -> {...}"; take the "after" side
        line = next((ln for ln in (item.text or "").splitlines() if ln.startswith("pricing")), "")
        after = line.split("->", 1)[-1]
        p = {k: v for k, v in re.findall(r"'(prompt|completion)':\s*'?([\d.eE-]+)", after)}
    usd_in, usd_out = _f(p.get("prompt")), _f(p.get("completion"))
    return (round(usd_in * 1e6, 6) if usd_in is not None else None,
            round(usd_out * 1e6, 6) if usd_out is not None else None)


def ingest_openrouter(db: Session, as_of: datetime) -> int:
    n = 0
    for item in db.execute(select(SourceItem).where(SourceItem.kind.in_(("entity_added", "entity_changed")),
                                                    SourceItem.available_at <= as_of)).scalars():
        meta = item.meta or {}
        if "openrouter" not in f"{meta.get('label') or ''} {meta.get('page_url') or ''} {item.url or ''}".lower():
            continue
        model = meta.get("entity_id")
        if not model:
            continue
        usd_in, usd_out = _or_pricing(item)
        if usd_in is None and usd_out is None:
            continue
        n += _put(db, model=model, lab=PROVIDER_LAB.get(model.split("/")[0]), benchmark="_price", score=None,
                  usd_in=usd_in, usd_out=usd_out, usd_per_mtok=_blend(usd_in, usd_out), licence=None,
                  source=f"item:{item.item_id}", source_ev=None, available_at=item.available_at)
    return n


def ingest(db: Session, as_of: datetime) -> int:
    n = 0
    for ins in db.execute(select(Insight).where(Insight.type.in_(MODEL_TYPES), Insight.status.in_(VISIBLE),
                                                Insight.available_at <= as_of)).scalars():
        n += ingest_insight(db, ins)
    n += ingest_openrouter(db, as_of)
    db.flush()
    return n


def snapshot(db: Session, as_of: datetime, *, benchmark: str | None = None) -> dict[str, Any]:
    prof = stack_profile()
    rows = db.execute(select(ModelBenchmark).where(ModelBenchmark.available_at <= as_of)
                      .order_by(ModelBenchmark.available_at, ModelBenchmark.created_at)).scalars().all()
    models: dict[str, dict[str, Any]] = {}
    for sm in prof.get("models") or []:
        models[sm["id"]] = {"id": sm["id"], "lab": sm.get("lab"), "scores": dict(sm.get("scores") or {}),
                            "usd_in": sm.get("usd_in"), "usd_out": sm.get("usd_out"),
                            "usd_per_mtok": _blend(sm.get("usd_in"), sm.get("usd_out")), "licence": sm.get("licence") or sm.get("license"),
                            "in_stack": True, "sources": ["stack"], "protocol": sm.get("comparison") or {}}
    for r in rows:
        m = models.setdefault(r.model, {"id": r.model, "lab": r.lab, "scores": {}, "usd_in": None, "usd_out": None,
                                        "usd_per_mtok": None, "licence": None, "in_stack": False, "sources": [], "protocol": {}})
        if r.score is not None and r.benchmark != "_price":
            m["scores"][r.benchmark] = r.score
            m["protocol"] = r.protocol or {}
        if r.usd_per_mtok is not None:
            m.update(usd_in=r.usd_in, usd_out=r.usd_out, usd_per_mtok=r.usd_per_mtok)
        m["licence"] = r.licence or m["licence"]
        m["lab"] = m["lab"] or r.lab
        m["sources"].append(r.source)
    counts = Counter(b for m in models.values() for b in m["scores"])
    bench = benchmark or (prof.get("primary_benchmark") if counts.get(prof.get("primary_benchmark"), 0) >= 2 else
                          (counts.most_common(1)[0][0] if counts else prof.get("primary_benchmark")))
    pts = [{"id": m["id"], "lab": m["lab"], "score": m["scores"].get(bench), "usd_per_mtok": m["usd_per_mtok"],
            "usd_in": m["usd_in"], "usd_out": m["usd_out"], "licence": m["licence"], "in_stack": m["in_stack"]}
           for m in models.values()]
    required = {"benchmark_version", "evaluation_protocol", "context_tokens", "score_unit", "price_basis"}
    protocols = {mid: sha256(model["protocol"]) for mid, model in models.items()
                 if required <= set(model["protocol"]) and all(model["protocol"].get(k) is not None for k in required)
                 and model.get("licence")}
    declared = [protocols[m["id"]] for m in models.values() if m["in_stack"] and m["id"] in protocols]
    cohort = declared[0] if declared else (Counter(protocols.values()).most_common(1)[0][0] if protocols else None)
    incomparable = [point["id"] for point in pts if protocols.get(point["id"]) != cohort or cohort is None]
    for point in pts:
        if point["id"] in incomparable:
            point["score"] = None
    ranked = op.price_performance_frontier(pts)
    stack = [p for p in ranked if p["in_stack"]]
    cap = (prof.get("budget") or {}).get("max_usd_per_mtok")
    beats = []
    for p in ranked:
        if p["in_stack"]:
            continue
        dom = [s["id"] for s in stack if op.dominates(p, s)]
        if dom:
            beats.append({"model": p["id"], "lab": p["lab"], "dominates": dom, "score": p["score"],
                          "usd_per_mtok": p["usd_per_mtok"],
                          "within_budget": cap is None or (p["usd_per_mtok"] or 0) <= cap})
    return {"as_of": as_of.isoformat(), "benchmark": bench, "comparison_digest": cohort,
            "incomparable": incomparable, "points": ranked,
            "frontier": [p["id"] for p in ranked if p["on_frontier"]], "stack": stack, "beats_stack": beats,
            "unscored": sorted(m["id"] for m in models.values() if m["scores"].get(bench) is None)}


def run(db: Session, as_of: datetime, *, run_id: str | None = None) -> dict[str, Any]:
    """Daily job: ingest, snapshot, diff against the last snapshot before ``as_of``, emit alert records."""
    ingested = ingest(db, as_of)
    snap = snapshot(db, as_of)
    prev = db.execute(select(Product).where(Product.kind == "frontier", Product.published_at < as_of)
                      .order_by(Product.published_at.desc()).limit(1)).scalar_one_or_none()
    before = (prev.sections or {}) if prev else {}
    same_bench = before.get("benchmark") == snap["benchmark"]
    old_front = set(before.get("frontier") or []) if same_bench else set()
    old_dom = {(b["model"], s) for b in (before.get("beats_stack") or []) for s in b["dominates"]} if same_bench else set()
    alerts = []
    for mid in snap["frontier"]:
        p = next(x for x in snap["points"] if x["id"] == mid)
        if mid not in old_front and not p["in_stack"]:
            rec = {"model": mid, "lab": p["lab"], "benchmark": snap["benchmark"], "score": p["score"],
                   "usd_per_mtok": p["usd_per_mtok"], "as_of": as_of.isoformat(),
                   "text": f"{mid} entered the price–performance frontier on {snap['benchmark']} "
                           f"({p['score']:g} at ${p['usd_per_mtok']:g}/Mtok)."}
            emit_alert(db, "frontier_entered", rec, key=f"frontier:{snap['benchmark']}:{mid}")
            alerts.append({"kind": "frontier_entered", **rec})
    for b in snap["beats_stack"]:
        for s in b["dominates"]:
            if (b["model"], s) in old_dom:
                continue
            rec = {"model": b["model"], "stack_model": s, "benchmark": snap["benchmark"], "lab": b["lab"],
                   "within_budget": b["within_budget"], "as_of": as_of.isoformat(),
                   "text": f"{b['model']} dominates stack model {s} on {snap['benchmark']} and price; "
                           f"verdict candidate: {'trial' if b['within_budget'] else 'watch (over budget)'}."}
            emit_alert(db, "dominates_stack", rec, key=f"dominates:{snap['benchmark']}:{b['model']}:{s}")
            alerts.append({"kind": "dominates_stack", **rec})
    db.add(Product(id=new_id("prd"), kind="frontier", key="price_performance", audience="ai_team",
                   period=as_of.date().isoformat(), title=f"Price–performance frontier {as_of.date()}",
                   body="\n".join(a["text"] for a in alerts) or "No frontier change.",
                   sections={k: snap[k] for k in ("benchmark", "frontier", "beats_stack", "as_of")} |
                   {"alerts": alerts}, status="published", writer="code", run_id=run_id, published_at=as_of))
    db.flush()
    return {"ingested": ingested, "alerts": alerts, "frontier": snap["frontier"]}
