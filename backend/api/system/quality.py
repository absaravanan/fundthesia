"""Quality page (U5): scorecards, rules with hit counts, trials, gate recall, filtered view with rescue."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, literal_column, select

from api.common import writer
from db.base import SessionLocal
from db.eval_models import EvalRun, Scorecard, Trial
from db.insight_models import SuppressionLog, WhyFlagged
from services.auth import Principal, current_principal
from services.auth.permissions import permission
from services.evals import frozen_pilot, supplemental
from services.insights import suppress

router = APIRouter(prefix="/system/quality", tags=["system"])
# a literal key: a bound parameter is rendered twice (select and group by) and Postgres treats them as different
ROW = WhyFlagged.materiality.op("->>")(literal_column("'row'"))


@router.get("")
def quality(p: Principal = Depends(current_principal)) -> dict:
    with SessionLocal() as db:
        rows = db.execute(select(ROW, func.count()).group_by(ROW)).all()
        return {"rule_hits": {r or "none": n for r, n in rows},
                "suppressed_by_rule": suppress.by_rule(db),
                "scorecards": [{"dim": s.dimension, "key": s.key, "n": s.n, "brier": s.brier, "hit": s.hit_rate,
                                "weight": s.weight, "proposed": s.proposed_weight}
                               for s in db.execute(select(Scorecard)).scalars()],
                "trials": [{"id": t.id, "hypothesis": t.hypothesis, "decision": t.decision, "metric": t.metric,
                            "challenger": t.challenger, "champion": t.champion}
                           for t in db.execute(select(Trial).where(Trial.decision != "archived").order_by(Trial.created_at.desc()).limit(50)).scalars()],
                "evals": [{"id": e.id, "suite": e.suite, "passed": e.passed, "metrics": e.metrics, "fingerprint": e.fingerprint, "at": e.created_at.isoformat()}
                          for e in db.execute(select(EvalRun).where(EvalRun.suite.not_in(('research_usefulness/v1', 'prospective_forecast/v1', 'workflow_value/v1', frozen_pilot.SUITE, supplemental.SUITE))).order_by(EvalRun.created_at.desc()).limit(20)).scalars()]}


@router.get("/filtered")
def filtered(rule: str | None = None, step: str | None = None, limit: int = Query(200, ge=1, le=1000), p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        q = select(SuppressionLog).order_by(SuppressionLog.created_at.desc()).limit(limit)
        if rule:
            q = q.where(SuppressionLog.rule == rule)
        if step:
            q = q.where(SuppressionLog.step == step)
        return [{"id": s.id, "unit": f"{s.unit_kind}:{s.unit_id}", "unit_kind": s.unit_kind, "unit_id": s.unit_id, "step": s.step, "rule": s.rule, "reason": s.reason,
                 "audience": s.audience, "rescued_by": s.rescued_by, "at": str(s.created_at), "detail": s.detail}
                for s in db.execute(q).scalars()]


@router.post("/filtered/{sup_id}/rescue")
def rescue(sup_id: str, p: Principal = Depends(writer)) -> dict:
    with SessionLocal() as db:
        try:
            suppress.rescue(db, sup_id, user=p.actor)
        except ValueError as exc:
            raise HTTPException(404, "Suppression not found") from exc
        db.commit()
    return {"rescued": sup_id}


@router.get("/rules")
def rules(pack: str | None = None, p: Principal = Depends(current_principal)) -> list[dict]:
    """ZEN decision tables rendered read-only with each row's rationale and hit count (UI ``RuleTable``)."""
    from db.config_models import ConfigObject
    from services.workspaces.runtime import default_pack
    pack = pack or default_pack()

    with SessionLocal() as db:
        hits = {r: n for r, n in db.execute(select(ROW, func.count()).group_by(ROW)).all()}
        sup = {r: n for r, n in db.execute(select(SuppressionLog.rule, func.count()).group_by(SuppressionLog.rule))}
        latest = db.execute(select(EvalRun).where(EvalRun.suite.not_in(('research_usefulness/v1', 'prospective_forecast/v1', 'workflow_value/v1', frozen_pilot.SUITE, supplemental.SUITE))).order_by(EvalRun.created_at.desc()).limit(1)).scalar_one_or_none()
        sens = ((latest.metrics or {}).get("sensitivity") if latest else None) or []
        out = []
        for row in db.execute(select(ConfigObject).where(ConfigObject.pack == pack, ConfigObject.kind == "rules",
                                                         ConfigObject.status == "active")).scalars():
            table = (row.body or {}).get("table") or {}
            out.append({"key": row.key, "version": row.version, "description": (row.body or {}).get("description"),
                        "inputs": table.get("inputs", []), "outputs": table.get("outputs", []),
                        "hit": table.get("hit"),
                        "rows": [{**r, "hits": hits.get(r.get("id"), 0) + sup.get(r.get("id"), 0)}
                                 for r in table.get("rows", [])],
                        "sensitivity": [s for s in sens if s.get("table", row.key) == row.key] if isinstance(sens, list)
                        else sens})
        return out


@router.get("/trials")
def trials(p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        return [{"id": t.id, "hypothesis": t.hypothesis, "metric": t.metric, "champion": t.champion,
                 "challenger": t.challenger, "decision": t.decision, "decided_by": t.decided_by, "reason": t.reason,
                 "config_hash": t.config_hash, "at": t.created_at.isoformat()}
                for t in db.execute(select(Trial).where(Trial.decision != "archived").order_by(Trial.created_at.desc()).limit(200)).scalars()]


@router.get("/pilots")
def recorded_pilots(p: Principal = Depends(permission("console:view_evals"))) -> list[dict]:
    with SessionLocal() as db:
        return frozen_pilot.list_pilots(db)


@router.get("/pilots/{pilot_id}")
def recorded_pilot(pilot_id: str, p: Principal = Depends(permission("console:view_evals"))) -> dict:
    with SessionLocal() as db:
        return frozen_pilot.detail(frozen_pilot.get(db, pilot_id))


@router.get("/pilots/{pilot_id}/items")
def recorded_pilot_items(pilot_id: str, p: Principal = Depends(permission("console:view_evals"))) -> list[dict]:
    with SessionLocal() as db:
        return frozen_pilot.get(db, pilot_id).metrics['items']


@router.get("/studies/{kind}")
def retained_studies(kind: str, p: Principal = Depends(permission("console:view_evals"))) -> list[dict]:
    with SessionLocal() as db:
        return supplemental.list_studies(db, kind)
