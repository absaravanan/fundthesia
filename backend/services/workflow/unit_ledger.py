"""Unit ledger (``item_stages``): per-unit status, version and cost per step.

* exact resume: units already ``done``/``dropped``/``abstained`` at the current version are skipped;
* "re-run where version < n" after a prompt or rules change;
* safe concurrency: claims use ``FOR UPDATE SKIP LOCKED`` so two workers never take the same unit;
* the noise funnel: counts per step and status.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.types import new_id, now
from db.workflow_models import ItemStage

TERMINAL = ("done", "dropped", "abstained")


class LostLease(RuntimeError):
    """This worker is no longer allowed to commit the unit's output."""


def owned(db: Session, *, namespace: str, unit_kind: str, unit_id: str, step: str,
          attempt_token: str) -> ItemStage:
    row = db.execute(select(ItemStage).where(
        ItemStage.namespace == namespace, ItemStage.unit_kind == unit_kind,
        ItemStage.unit_id == unit_id, ItemStage.step == step,
    ).with_for_update().execution_options(populate_existing=True)).scalar_one_or_none()
    if (row is None or row.status != "running" or not attempt_token
            or row.attempt_token != attempt_token or row.lease_expires_at is None
            or row.lease_expires_at <= now()):
        raise LostLease(f"lost unit lease: {namespace}/{unit_kind}/{unit_id}/{step}")
    if row.run_id:
        from db.workflow_models import WorkflowRun
        run = db.get(WorkflowRun, row.run_id)
        if run is not None and run.status == "cancelled":
            raise LostLease("workflow cancelled before output commit")
    return row


def heartbeat(db: Session, *, namespace: str = "live:frontier", unit_kind: str, unit_id: str,
              step: str, attempt_token: str, lease_s: int = 900) -> None:
    row = owned(db, namespace=namespace, unit_kind=unit_kind, unit_id=unit_id,
                step=step, attempt_token=attempt_token)
    row.lease_expires_at, row.updated_at = now() + timedelta(seconds=lease_s), now()
    db.flush()



def claim(db: Session, *, unit_kind: str, step: str, unit_ids: Iterable[str], version: int = 1,
          version_key: str = "", run_id: str | None = None, worker: str = "local", lease_s: int = 900, namespace: str = "live:frontier") -> list[str]:
    if lease_s <= 0:
        raise ValueError("lease_s must be positive")
    ids = list(dict.fromkeys(unit_ids))
    if not ids:
        return []
    db.execute(
        insert(ItemStage)
        .values([{"namespace": namespace, "unit_kind": unit_kind, "unit_id": u, "step": step, "version": version, "version_key": version_key,
                  "status": "pending", "updated_at": now()} for u in ids])
        .on_conflict_do_nothing()
    )
    rows = db.execute(
        select(ItemStage)
        .where(
            ItemStage.namespace == namespace, ItemStage.unit_kind == unit_kind, ItemStage.step == step, ItemStage.unit_id.in_(ids),
            (ItemStage.status.in_(("pending", "failed")))
            | ((ItemStage.status.in_(TERMINAL)) & ((ItemStage.version != version) | (ItemStage.version_key != version_key)))
            | ((ItemStage.status == "running") & (ItemStage.lease_expires_at <= now())),
        )
        .with_for_update(skip_locked=True)
    ).scalars().all()
    t = now()
    for r in rows:
        r.status, r.claimed_by, r.claimed_at, r.run_id = "running", worker, t, run_id
        r.version, r.version_key, r.attempts, r.updated_at = version, version_key, r.attempts + 1, t
        r.attempt_token, r.lease_expires_at = new_id("attempt"), t + timedelta(seconds=lease_s)
        db.info.setdefault("unit_claims", {})[(namespace, unit_kind, r.unit_id, step)] = r.attempt_token
    db.flush()
    claimed = {r.unit_id for r in rows}
    return [u for u in ids if u in claimed]


def finish(db: Session, *, unit_kind: str, unit_id: str, step: str, status: str, cost_usd: float = 0.0,
           drop_reason: str | None = None, output_ref: str | None = None,
           namespace: str = "live:frontier", attempt_token: str | None = None) -> None:
    if status not in ("done", "dropped", "abstained", "failed"):
        raise ValueError(status)
    token = attempt_token or db.info.get("unit_claims", {}).get((namespace, unit_kind, unit_id, step))
    row = owned(db, namespace=namespace, unit_kind=unit_kind, unit_id=unit_id, step=step, attempt_token=token)
    row.status, row.drop_reason, row.output_ref, row.updated_at = status, drop_reason, output_ref, now()
    row.cost_usd = (row.cost_usd or 0.0) + cost_usd
    row.claimed_by = None
    db.flush()


def invalidate(db: Session, *, unit_kind: str, unit_id: str, steps: list[str] | None = None, namespace: str = "live:frontier") -> int:
    """The unit changed (e.g. a story gained a member): every downstream step must process it again."""
    q = select(ItemStage).where(ItemStage.namespace == namespace, ItemStage.unit_kind == unit_kind, ItemStage.unit_id == unit_id)
    if steps:
        q = q.where(ItemStage.step.in_(steps))
    rows = db.execute(q).scalars().all()
    for r in rows:
        r.status, r.updated_at, r.attempt_token = "pending", now(), None
    db.flush()
    return len(rows)


def stale_units(db: Session, *, unit_kind: str, step: str, version: int) -> list[str]:
    """Units processed at an older version: the 're-run where version < n' set."""
    return list(db.execute(select(ItemStage.unit_id).where(
        ItemStage.unit_kind == unit_kind, ItemStage.step == step, ItemStage.version < version)).scalars())


def status_of(db: Session, unit_kind: str, unit_id: str, step: str, namespace: str = "live:frontier") -> str | None:
    row = db.get(ItemStage, (namespace, unit_kind, unit_id, step))
    return row.status if row else None


def funnel(db: Session, *, unit_kind: str = "item", steps: list[str] | None = None,
           run_id: str | None = None) -> list[dict]:
    q = select(ItemStage.step, ItemStage.status, func.count(), func.coalesce(func.sum(ItemStage.cost_usd), 0.0)) \
        .where(ItemStage.unit_kind == unit_kind)
    if steps:
        q = q.where(ItemStage.step.in_(steps))
    if run_id:
        q = q.where(ItemStage.run_id == run_id)
    out: dict[str, dict] = {}
    for step, status, n, cost in db.execute(q.group_by(ItemStage.step, ItemStage.status)):
        d = out.setdefault(step, {"step": step, "total": 0, "cost_usd": 0.0})
        d[status] = n
        d["total"] += n
        d["cost_usd"] = round(d["cost_usd"] + float(cost), 6)
    order = {s: i for i, s in enumerate(steps or [])}
    return sorted(out.values(), key=lambda d: order.get(d["step"], 999))


def drop_reasons(db: Session, *, step: str, unit_kind: str = "item", limit: int = 20) -> list[tuple[str, int]]:
    q = select(ItemStage.drop_reason, func.count()).where(
        ItemStage.unit_kind == unit_kind, ItemStage.step == step, ItemStage.status == "dropped"
    ).group_by(ItemStage.drop_reason).order_by(func.count().desc()).limit(limit)
    return [(r or "", n) for r, n in db.execute(q)]


def reset_lock_timeout(db: Session, ms: int = 5000) -> None:
    db.execute(text(f"set local lock_timeout = {int(ms)}"))
