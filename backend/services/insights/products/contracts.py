"""Compute-contract ledger (FEATURES C10b, ARCHITECTURE §4.8): ``lab_compute_contracts`` holds one observation per
(lab, counterparty, compute_deal insight) with the change it made (new / changed / delayed / cancelled / completed /
unchanged); ``ledger(as_of)`` folds the observations visible at ``as_of``. ``sync`` persists observations and emits
alert-worthy change records (outbox ``signal_alert`` + a follow-up watch) for new / changed / delayed / cancelled."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.data_models import LabComputeContract
from db.insight_models import FollowUp, Insight
from db.types import new_id
from services.features import operators as op
from services.insights.products._common import VISIBLE, basis_of, emit_alert, lab_of, type_fields

ALERT_STATUSES = ("new", "changed", "delayed", "cancelled")


def _num(v: Any, family: str | None = None) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    from services.verify.numbers import parse

    nums = [n for n in parse(str(v)) if family is None or n.family == family]
    return float(nums[0].value) if nums else None


def _date(v: Any) -> date | None:
    if not v:
        return None
    if isinstance(v, date):
        return v
    try:
        return datetime.fromisoformat(str(v)[:10]).date()
    except ValueError:
        return None


def observation(db: Session, ins: Insight) -> dict[str, Any]:
    tf = type_fields(db, ins)
    cp = tf.get("counterparty") or next((p["ticker"] for p in ins.exposure_paths or []
                                         if p.get("direction") == "supplier"), None) or "unknown"
    mw = _num(tf.get("capacity_mw"), None if isinstance(tf.get("capacity_mw"), (int, float)) else "power")
    if mw is None and tf.get("capacity_gw") is not None:
        mw = (_num(tf["capacity_gw"]) or 0) * 1000 or None
    usd = _num(tf.get("value_usd") if tf.get("value_usd") is not None else tf.get("usd"))
    per = _num(tf.get("usd_per_mw"))
    if per is None and usd and mw:
        per = round(usd / mw, 2)
    if usd is None and per and mw:
        usd = round(per * mw, 2)
    declared = str(tf.get("status") or "").lower() or None
    return {"lab": lab_of(ins) or "unknown", "counterparty": str(cp), "capacity_mw": mw, "usd": usd,
            "usd_per_mw": per, "term_years": _num(tf.get("term_years")), "prepaid_share": _num(tf.get("prepaid_share")),
            "site": tf.get("site"), "power_status": tf.get("power_status"), "start_date": _date(tf.get("start_date")),
            "declared": declared if declared not in ("unknown", "") else None, "basis": basis_of(ins),
            "insight_id": ins.id, "evidence": list(ins.evidence_ids or [])[:4], "available_at": ins.available_at}


def _row_obs(r: LabComputeContract) -> dict[str, Any]:
    return {"lab": r.lab, "counterparty": r.counterparty, "capacity_mw": r.capacity_mw, "usd": r.usd,
            "usd_per_mw": r.usd_per_mw, "term_years": r.term_years, "prepaid_share": r.prepaid_share, "site": r.site,
            "power_status": r.power_status, "start_date": r.start_date, "declared": r.status, "basis": r.basis,
            "insight_id": r.insight_id, "evidence": r.evidence, "available_at": r.available_at,
            "_status": r.status, "_changes": r.changes}


def _fold(observations: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    state: dict[tuple[str, str], dict[str, Any]] = {}
    for o in sorted(observations, key=lambda o: (o["available_at"], o["insight_id"])):
        key = (o["lab"], o["counterparty"])
        prev = state.get(key)
        status, changes = (o["_status"], o["_changes"]) if "_status" in o else \
            op.contract_change(prev, o, declared=o.get("declared"))
        cur = {**(prev or {})}
        for f in op.CONTRACT_FIELDS:
            if o.get(f) is not None:
                cur[f] = o[f]
        at = o["available_at"]
        cur.update(lab=o["lab"], counterparty=o["counterparty"], basis=o["basis"],
                   status=status if status != "unchanged" else (prev or {}).get("status", "new"),
                   first_seen=(prev or {}).get("first_seen") or at.isoformat(), last_change=at.isoformat(),
                   insight_id=o["insight_id"], evidence_ids=o["evidence"], changes=changes,
                   history=[*((prev or {}).get("history") or []),
                            {"at": at.isoformat(), "status": status, "insight": o["insight_id"]}])
        state[key] = cur
    return state


def _out(c: dict[str, Any]) -> dict[str, Any]:
    out = dict(c)
    for f in op.CONTRACT_FIELDS:
        out.setdefault(f, None)
    out["value_usd"] = c.get("usd")
    out["start_date"] = c["start_date"].isoformat() if isinstance(c.get("start_date"), date) else c.get("start_date")
    out["changes"] = {k: {kk: (vv.isoformat() if isinstance(vv, date) else vv) for kk, vv in v.items()}
                      for k, v in (c.get("changes") or {}).items()}
    return out


def _visible(db: Session, as_of: datetime) -> list[Insight]:
    return db.execute(select(Insight).where(Insight.type == "compute_deal", Insight.available_at <= as_of,
                                            Insight.status.in_(VISIBLE)).order_by(Insight.available_at)).scalars().all()


def ledger(db: Session, *, as_of: datetime, lab_id: str | None = None, counterparty: str | None = None
           ) -> list[dict[str, Any]]:
    """Contracts as of a date. Persisted observations win; visible insights not yet synced are derived in memory
    (same rules), so the ledger is right before the job has run."""
    rows = db.execute(select(LabComputeContract).where(LabComputeContract.available_at <= as_of)).scalars().all()
    obs = [_row_obs(r) for r in rows]
    done = {r.insight_id for r in rows}
    obs += [observation(db, i) for i in _visible(db, as_of) if i.id not in done]
    out = []
    for c in _fold(obs).values():
        if lab_id and c["lab"] != lab_id or counterparty and counterparty.upper() not in str(c["counterparty"]).upper():
            continue
        out.append(_out(c))
    return sorted(out, key=lambda c: c["last_change"], reverse=True)


def sync(db: Session, as_of: datetime) -> dict[str, Any]:
    """Persist observations for visible compute_deal insights and emit change alerts (idempotent)."""
    rows = db.execute(select(LabComputeContract).where(LabComputeContract.available_at <= as_of)).scalars().all()
    done = {(r.lab, r.counterparty, r.insight_id) for r in rows}
    obs = [_row_obs(r) for r in rows]
    alerts = []
    for ins in _visible(db, as_of):
        o = observation(db, ins)
        if (o["lab"], o["counterparty"], o["insight_id"]) in done:
            continue
        prior = _fold([x for x in obs if (x["available_at"], x["insight_id"]) < (o["available_at"], o["insight_id"])])
        status, changes = op.contract_change(prior.get((o["lab"], o["counterparty"])), o, declared=o.get("declared"))
        jchanges = {k: {kk: (vv.isoformat() if isinstance(vv, date) else vv) for kk, vv in v.items()}
                    for k, v in changes.items()}
        db.add(LabComputeContract(
            id=new_id("cc"), lab=o["lab"], counterparty=o["counterparty"], capacity_mw=o["capacity_mw"], usd=o["usd"],
            usd_per_mw=o["usd_per_mw"], term_years=o["term_years"], prepaid_share=o["prepaid_share"], site=o["site"],
            power_status=o["power_status"], start_date=o["start_date"], status=status, changes=jchanges,
            basis=o["basis"], insight_id=o["insight_id"], evidence=o["evidence"], available_at=o["available_at"]))
        obs.append({**o, "_status": status, "_changes": jchanges})
        if status in ALERT_STATUSES:
            alerts.append(_alert(db, o, status, jchanges))
    db.flush()
    return {"observations": len(obs), "alerts": alerts}


def _alert(db: Session, o: dict[str, Any], status: str, changes: dict[str, Any]) -> dict[str, Any]:
    mw = f"{o['capacity_mw']:g} MW" if o.get("capacity_mw") else "capacity n/a"
    text = f"Compute contract {status}: {o['lab']} ↔ {o['counterparty']} ({mw})" + \
        (f"; changed: {', '.join(changes)}" if changes else "")
    rec = {"insight_id": o["insight_id"], "lab": o["lab"], "counterparty": o["counterparty"], "status": status,
           "changes": changes, "capacity_mw": o.get("capacity_mw"), "evidence": o["evidence"], "text": text,
           "thesis": "T3", "available_at": o["available_at"].isoformat()}
    emit_alert(db, "contract_change", rec, key=f"contract:{o['lab']}:{o['counterparty']}:{o['insight_id']}")
    db.add(FollowUp(id=new_id("fu"), insight_id=o["insight_id"], kind="watch" if status == "new" else "catalyst",
                    text=f"{text}; watch for the next term change, start date or cancellation.",
                    entities=[o["lab"]], rule={"entities": [o["lab"]], "types": ["compute_deal"],
                                               "keywords": [o["counterparty"]]},
                    created_at=o["available_at"]))
    return rec
