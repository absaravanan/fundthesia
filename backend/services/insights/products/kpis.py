"""Lab KPI tracker (FEATURES C10, ARCHITECTURE §4.8): ``lab_kpis`` rows (reported | estimate, with evidence), mirrored
into the feature store under the names the lab page reads (``arr_usd_bn``, ``qoq_growth_pct``, ``cash_usd_bn``,
``headcount``, ``funding_usd_bn``, ``contracted_compute_gw``, ``open_roles``, ``usd_per_mtok``, ``releases_90d``).

Sources: financing insights (type_fields metric/value, amount_usd, valuation_usd); job postings (open roles);
``model_benchmarks`` prices (flagship $/Mtok); release / open_model insights (90-day cadence); the contract ledger
(contracted GW). Every read is ``available_at <= as_of``."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.data_models import LabKpi, ModelBenchmark
from db.insight_models import Insight
from db.kg_models import Node
from db.platform_models import SourceItem
from db.types import new_id
from services.features import store as fstore
from services.insights.products._common import VISIBLE, basis_of, lab_of, type_fields

KPI_METRICS = {"arr": "arr_usd_bn", "revenue run-rate": "arr_usd_bn", "run-rate": "arr_usd_bn",
               "qoq growth": "qoq_growth_pct", "growth": "qoq_growth_pct", "cash": "cash_usd_bn",
               "headcount": "headcount", "employees": "headcount", "valuation": "valuation_usd_bn"}
UNITS = {"arr_usd_bn": "USD bn", "cash_usd_bn": "USD bn", "funding_usd_bn": "USD bn", "valuation_usd_bn": "USD bn",
         "qoq_growth_pct": "pct", "headcount": "count", "open_roles": "count", "releases_90d": "count",
         "usd_per_mtok": "USD/Mtok", "contracted_compute_gw": "GW"}


def record(db: Session, *, lab: str, metric: str, value: float | None, as_of: datetime, available_at: datetime,
           basis: str = "estimate", unit: str | None = None, inputs: list[str] | None = None,
           insight_id: str | None = None, producer: str = "code", extra: dict | None = None) -> LabKpi:
    """Upsert a KPI point and its feature-store mirror (the feature row carries the evidence id)."""
    from db.measurements import validate_inputs
    from infra.workspace import CURRENT_WORKFLOW_RUN
    validate_inputs(db, insight_id=insight_id, run_id=CURRENT_WORKFLOW_RUN.get())
    unit = unit or UNITS.get(metric)
    feat = fstore.put(db, entity=lab, name=metric, value=value, as_of=as_of, available_at=available_at, unit=unit,
                      value_json={"basis": basis, **(extra or {})}, inputs=inputs or [], producer=producer)
    db.execute(insert(LabKpi).values(
        id=new_id("kpi"), lab=lab, metric=metric, value=value, unit=unit, basis=basis, as_of=as_of,
        available_at=available_at, source_ev=feat.source_ev, insight_id=insight_id, producer=producer,
    ).on_conflict_do_update(constraint="uq_lab_kpi_point", set_={"value": value, "basis": basis,
                                                                 "available_at": available_at,
                                                                 "source_ev": feat.source_ev}))
    db.flush()
    from db.measurements import write_key
    return db.execute(select(LabKpi).where(LabKpi.lab == lab, LabKpi.metric == metric, LabKpi.as_of == as_of,
                                           LabKpi.producer == producer, LabKpi.analysis_key == write_key())
                      .execution_options(populate_existing=True)).scalar_one()


def _money_bn(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return round(float(v) / 1e9, 6) if abs(v) >= 1e6 else float(v)
    from services.verify.numbers import parse

    nums = [n for n in parse(str(v)) if n.family == "money"]
    return round(nums[0].value / 1e9, 6) if nums else None


def from_financing(db: Session, insight: Insight) -> int:
    """Financing insight → KPI points: metric/value (ARR, growth, cash, headcount, valuation), amount → funding."""
    lab = lab_of(insight)
    if not lab or insight.available_at is None:
        return 0
    tf = type_fields(db, insight)
    basis = basis_of(insight)
    at = insight.available_at
    pts: list[tuple[str, float]] = []
    metric = str(tf.get("metric") or "").lower()
    name = next((v for k, v in KPI_METRICS.items() if k in metric), None)
    if name and tf.get("value") not in (None, ""):
        from services.verify.numbers import parse

        nums = parse(str(tf["value"]))
        if nums:
            n = (next((x for x in nums if x.family == "pct"), None) if name == "qoq_growth_pct" else
                 next((x for x in nums if x.family == "money"), None) if name.endswith("usd_bn") else nums[0]) or nums[0]
            pts.append((name, round(n.value / 1e9, 6) if n.family == "money" else n.value))
    if tf.get("amount_usd") is not None:
        v = _money_bn(tf["amount_usd"])
        if v is not None:
            pts.append(("funding_usd_bn", v))
    if tf.get("valuation_usd") is not None and name != "valuation_usd_bn":
        v = _money_bn(tf["valuation_usd"])
        if v is not None:
            pts.append(("valuation_usd_bn", v))
    for metric_name, value in pts:
        record(db, lab=lab, metric=metric_name, value=value, as_of=at, available_at=at, basis=basis,
               inputs=insight.evidence_ids[:3], insight_id=insight.id, producer=f"insight:{insight.id}")
    return len(pts)


# ---- periodic series ---------------------------------------------------------------------------------------


def open_roles(db: Session, lab: str, as_of: datetime, *, days: int = 90) -> int:
    """Open roles ≈ postings seen in the window minus removals seen in it (job-board snapshots)."""
    def n(kind: str) -> int:
        return db.execute(select(func.count()).select_from(SourceItem).where(
            SourceItem.kind == kind, SourceItem.entities.contains([lab]), SourceItem.available_at <= as_of,
            SourceItem.available_at > as_of - timedelta(days=days))).scalar_one()
    return max(0, n("job_posted") - n("job_removed"))


def releases_90d(db: Session, lab: str, as_of: datetime) -> int:
    rows = db.execute(select(Insight.entities).where(
        Insight.type.in_(("release", "open_model")), Insight.status.in_(VISIBLE), Insight.available_at <= as_of,
        Insight.available_at > as_of - timedelta(days=90))).scalars().all()
    return sum(1 for ents in rows if lab in (ents or []))


def flagship_price(db: Session, lab: str, as_of: datetime) -> dict[str, Any] | None:
    """Flagship = the lab's best-scoring model with a price, else its most expensive priced model."""
    rows = db.execute(select(ModelBenchmark).where(ModelBenchmark.lab == lab, ModelBenchmark.available_at <= as_of)
                      .order_by(ModelBenchmark.available_at)).scalars().all()
    price: dict[str, float] = {}
    score: dict[str, float] = {}
    for r in rows:
        if r.usd_per_mtok is not None:
            price[r.model] = r.usd_per_mtok
        if r.score is not None and r.benchmark != "_price":
            score[r.model] = max(score.get(r.model, float("-inf")), r.score)
    if not price:
        return None
    scored = [m for m in price if m in score]
    model = max(scored, key=lambda m: score[m]) if scored else max(price, key=lambda m: price[m])
    return {"model": model, "usd_per_mtok": price[model]}


def labs(db: Session) -> list[str]:
    return [n for n, in db.execute(select(Node.id).where(Node.kind == "lab", Node.redirect_to.is_(None)))]


def run_daily(db: Session, as_of: datetime, *, lab_ids: list[str] | None = None) -> dict[str, int]:
    """Daily job: open roles, release cadence and flagship $/Mtok per lab, plus contracted GW from the ledger."""
    from services.insights.products.contracts import ledger

    stats = {"points": 0, "labs": 0}
    contracts = ledger(db, as_of=as_of)
    for lab in lab_ids or labs(db):
        stats["labs"] += 1
        pts: list[tuple[str, float | None, dict]] = [("open_roles", open_roles(db, lab, as_of), {}),
                                                      ("releases_90d", releases_90d(db, lab, as_of), {})]
        fp = flagship_price(db, lab, as_of)
        if fp:
            pts.append(("usd_per_mtok", fp["usd_per_mtok"], {"model": fp["model"]}))
        mw = [c["capacity_mw"] for c in contracts if c["lab"] == lab and c.get("capacity_mw")
              and c["status"] not in ("cancelled", "completed")]
        if mw:
            pts.append(("contracted_compute_gw", round(sum(mw) / 1000, 4), {"contracts": len(mw)}))
        for metric, value, extra in pts:
            prev = fstore.latest(db, lab, metric, as_of)
            if prev is not None and prev.value == value:
                continue  # unchanged: keep the series sparse
            record(db, lab=lab, metric=metric, value=value, as_of=as_of, available_at=as_of, basis="estimate",
                   producer="job:kpis", extra=extra)
            stats["points"] += 1
    return stats


def series(db: Session, lab: str, as_of: datetime, metrics: list[str] | None = None) -> dict[str, list[dict]]:
    q = select(LabKpi).where(LabKpi.lab == lab, LabKpi.available_at <= as_of)
    if metrics:
        q = q.where(LabKpi.metric.in_(metrics))
    out: dict[str, list[dict]] = {}
    for r in db.execute(q.order_by(LabKpi.as_of)).scalars():
        out.setdefault(r.metric, []).append({"as_of": r.as_of.isoformat(), "value": r.value, "unit": r.unit,
                                             "basis": r.basis, "source_ev": r.source_ev, "insight_id": r.insight_id})
    return out
