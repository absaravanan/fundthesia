"""Ops page: SLOs (freshness, pipeline lag, alert latency, verify pass rate, spend), source freshness, connector
lag, dead-letter depth, budget burn by scope, cache hit rate, abstention and verifier-drop rates, watchdog alerts.
``/summary`` is the compact health block for Today's right rail and banners."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from db.base import SessionLocal
from db.insight_models import SuppressionLog
from db.llm_models import LLMCall as LlmCall
from db.platform_models import Connection, DeadLetter
from db.workflow_models import ItemStage
from services.auth import Principal, current_principal
from services.llm.budget import burn

router = APIRouter(prefix="/system/ops", tags=["system"])


def _sources(db, now: datetime) -> list[dict]:
    out = []
    for c in db.execute(select(Connection).where(Connection.category == "source").order_by(Connection.name)).scalars():
        age = (now - c.last_success_at).total_seconds() / 3600 if c.last_success_at else None
        out.append({"id": c.connection_id, "name": c.name, "type": c.connector_type, "status": c.status, "enabled": c.is_enabled,
                    "last_success_at": c.last_success_at.isoformat() if c.last_success_at else None,
                    "last_item_at": c.last_item_at.isoformat() if c.last_item_at else None,
                    "age_h": round(age, 1) if age is not None else None,
                    "stale": bool(c.is_enabled and (age is None or age > (c.quiet_after_hours or 24)))})
    return out


def _rates(db, since: datetime) -> dict:
    from infra.workspace import workspace_id
    db.check_scope()
    db.flush()
    calls = db.connection().execute(select(LlmCall.cache_hit, LlmCall.outcome, func.count()).where(
        LlmCall.workspace_id == workspace_id(), LlmCall.ts >= since)
                       .group_by(LlmCall.cache_hit, LlmCall.outcome)).all()
    total = sum(n for *_, n in calls)
    hits = sum(n for h, _, n in calls if h)
    abst = sum(n for _, o, n in calls if o in ("abstain", "abstained"))
    stages = dict(db.execute(select(ItemStage.status, func.count()).where(ItemStage.step == "verify")
                             .group_by(ItemStage.status)).all())
    vtot = sum(stages.values())
    drops = db.execute(select(func.count()).select_from(SuppressionLog).where(
        SuppressionLog.created_at >= since, SuppressionLog.step.in_(("verify", "judge", "publish_gate")))).scalar_one()
    return {"llm_calls_7d": total, "cache_hit_rate": round(hits / total, 3) if total else None,
            "abstention_rate": round(abst / total, 3) if total else None,
            "verifier_drop_rate": round(stages.get("dropped", 0) / vtot, 3) if vtot else None,
            "verifier_drops_7d": drops}


@router.get("")
def ops(p: Principal = Depends(current_principal)) -> dict:
    from services.ops.slo import slos

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        return {"slos": slos(db), "budgets": burn(db), "sources": _sources(db, now),
                "dlq_depth": db.execute(select(func.count()).select_from(DeadLetter)).scalar_one(),
                "rates": _rates(db, now - timedelta(days=7)),
                "watchdog": _watchdog(db, now)}


def _watchdog(db, now: datetime) -> list[dict]:
    try:
        from services.ops.watchdog import findings

        return findings(db, now)
    except Exception as exc:  # noqa: BLE001 - the page must render even if a rule errors
        return [{"rule": "watchdog_error", "detail": str(exc)}]


@router.get("/summary")
def summary(p: Principal = Depends(current_principal)) -> dict:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        src = _sources(db, now)
        stale = [s["name"] for s in src if s["enabled"] and s["stale"]]
        b = [x for x in burn(db)["budgets"] if x["pct"] is not None and x["pct"] >= 80]
        return {"ok": any(s["enabled"] for s in src) and not stale and not b, "sources": len(src), "stale": stale, "budget_alerts": b,
                "dlq_depth": db.execute(select(func.count()).select_from(DeadLetter)).scalar_one()}


@router.get("/repair-requests")
def repair_requests(status: str = "open", p: Principal = Depends(current_principal)) -> list[dict]:
    """Broken / redirected / silent channels waiting for repair (register agent or block repair mode)."""
    from db.platform_models import RepairRequest

    with SessionLocal() as db:
        return [{"id": r.request_id, "kind": r.kind, "ref": r.ref, "connection_id": r.connection_id,
                 "reason": r.reason, "details": r.details, "status": r.status, "at": r.created_at.isoformat()}
                for r in db.execute(select(RepairRequest).where(RepairRequest.status == status)
                                    .order_by(RepairRequest.created_at.desc()).limit(200)).scalars()]
