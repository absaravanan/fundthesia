"""Budget ledger: caps per scope (global | workflow | source | agent) and period (day | month | total).

On a breached cap the gateway applies the budget's action: ``skip_llm`` (abstain, the
step degrades to its deterministic path), ``hold`` (queue the request for the next
period) or ``degrade`` (re-resolve with a cheaper profile). Every switch is logged in
``budget_events``. Hard caps (admin policy) only shrink from the UI or an agent.
"""

from __future__ import annotations

import contextlib
import contextvars
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from db.llm_models import Budget, BudgetEvent, LLMCall, SpendReservation
from db.types import new_id, now
from services.llm.roles import load_policy


class BudgetError(ValueError):
    pass


@dataclass
class BudgetDecision:
    action: str | None  # None = proceed
    budget: Budget | None = None
    spent: float = 0.0
    degrade_to: str | None = None


def period_start(period: str, at: datetime | None = None) -> datetime | None:
    at = at or now()
    if period == "day":
        return at.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "month":
        return at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if period == "week":
        d = at.replace(hour=0, minute=0, second=0, microsecond=0)
        return d - timedelta(days=d.weekday())
    return None  # total


_SCOPE_COL = {"workflow": LLMCall.workflow, "source": LLMCall.source, "agent": LLMCall.agent, "run": LLMCall.run_id}


def spent(db: Session, b: Budget, at: datetime | None = None) -> float:
    q = select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0)).where(LLMCall.spend_id.is_(None))
    start = period_start(b.period, at)
    if start is not None:
        q = q.where(LLMCall.ts >= start)
    if b.scope != "global":
        col = _SCOPE_COL[b.scope]
        if b.scope_key != "*":
            q = q.where(col == b.scope_key)
        else:
            q = q.where(col.is_not(None))
    # Privacy applies to detailed receipts, not to accounting. Use numeric-only
    # aggregates with explicit workspace predicates so one member cannot evade
    # a fund's cap by spending through private chats.
    from infra.workspace import workspace_id
    deployment_cap = b.hard and b.scope == "global"
    pending = select(func.coalesce(func.sum(case(
        (SpendReservation.status == "settled", SpendReservation.cost_usd),
        else_=SpendReservation.estimate_usd)), 0.)).where(SpendReservation.status != "released")
    if start is not None:
        pending = pending.where(SpendReservation.created_at >= start)
    if b.scope != "global":
        key = "run_id" if b.scope == "run" else b.scope
        value = SpendReservation.ref[key].astext
        pending = pending.where(value == b.scope_key if b.scope_key != "*" else value.is_not(None))
    if not deployment_cap:
        q = q.where(LLMCall.workspace_id == workspace_id())
        pending = pending.where(SpendReservation.workspace_id == workspace_id())
    db.check_scope()
    db.flush()
    return float(db.connection().execute(q).scalar_one()) + float(db.connection().execute(pending).scalar_one())


def ensure_hard_budgets(db: Session) -> None:
    """Install admin caps from policy.yaml (idempotent). Existing caps are lowered, never raised."""
    for spec in load_policy().get("hard_budgets") or []:
        row = db.execute(select(Budget).where(Budget.scope == spec["scope"], Budget.scope_key == spec["scope_key"],
                                              Budget.period == spec["period"])).scalar_one_or_none()
        if row is None:
            db.add(Budget(id=new_id("bud"), hard=True, **spec))
        else:
            row.hard = True
            row.cap_usd = min(row.cap_usd, float(spec["cap_usd"]))
    db.flush()


def set_budget(db: Session, *, scope: str, scope_key: str = "*", period: str = "day", cap_usd: float,
               action: str = "skip_llm", degrade_to: str | None = None, actor_role: str = "admin") -> Budget:
    if scope not in ("global", "workflow", "source", "agent", "run"):
        raise BudgetError(f"unknown scope {scope}")
    if action not in ("skip_llm", "hold", "degrade"):
        raise BudgetError(f"unknown action {action}")
    if action == "degrade" and not degrade_to:
        raise BudgetError("degrade needs degrade_to (a cheaper profile)")
    row = db.execute(select(Budget).where(Budget.scope == scope, Budget.scope_key == scope_key,
                                          Budget.period == period)).scalar_one_or_none()
    if row is None:
        row = Budget(id=new_id("bud"), scope=scope, scope_key=scope_key, period=period, cap_usd=cap_usd,
                     action=action, degrade_to=degrade_to)
        db.add(row)
    else:
        if row.hard and cap_usd > row.cap_usd:
            raise BudgetError(f"hard cap {scope}/{scope_key}/{period} can only shrink (is {row.cap_usd})")
        row.cap_usd, row.action, row.degrade_to, row.updated_at = cap_usd, action, degrade_to, now()
    db.flush()
    return row


def workspace_settings_budget(db: Session) -> Budget | None:
    """The active workspace ceiling applies even to previously pinned jobs.

    This is a projection of immutable settings, not a second mutable budget row.
    The reservation lock serializes its liabilities just like persisted caps.
    """
    from db.workspace_models import Workspace
    from infra.workspace import workspace_id
    from services.workspaces import active_config
    workspace = db.get(Workspace, workspace_id())
    if workspace is None:
        raise BudgetError("workspace budget configuration is unavailable")
    revision = active_config(db, workspace)
    cap = (revision.body.get("operations") or {}).get("monthly_budget_usd")
    if cap is None:
        return None
    return Budget(id=f"workspace-settings:{revision.version}", scope="global", scope_key="*", period="month",
                  cap_usd=float(cap), action="skip_llm", hard=False)


def check(db: Session, ref: dict[str, Any], estimate_usd: float = 0.0) -> BudgetDecision:
    """Most restrictive breached budget wins (hold > skip_llm > degrade)."""
    wanted = [("global", "*")]
    for scope in ("workflow", "source", "agent", "run"):
        if scope == "run" and ref.get("run_id"):
            ref = {**ref, "run": ref["run_id"]}
        if ref.get(scope):
            wanted += [(scope, ref[scope]), (scope, "*")]
    rows = db.execute(select(Budget)).scalars().all()
    workspace_cap = workspace_settings_budget(db)
    if workspace_cap is not None:
        rows.append(workspace_cap)
    breached: list[tuple[Budget, float]] = []
    for b in rows:
        if (b.scope, b.scope_key) not in wanted:
            continue
        s = spent(db, b)
        if s + estimate_usd > b.cap_usd:
            breached.append((b, s))
    if not breached:
        return BudgetDecision(action=None)
    order = {"hold": 0, "skip_llm": 1, "degrade": 2}
    b, s = sorted(breached, key=lambda x: order[x[0].action])[0]
    db.add(BudgetEvent(id=new_id("bev"), budget_id=b.id, scope=b.scope, scope_key=b.scope_key, action=b.action,
                       spent_usd=s, cap_usd=b.cap_usd, ref={k: v for k, v in ref.items() if v}))
    db.flush()
    return BudgetDecision(action=b.action, budget=b, spent=s, degrade_to=b.degrade_to)


def burn(db: Session) -> dict[str, Any]:
    out = []
    rows = list(db.execute(select(Budget)).scalars())
    workspace_cap = workspace_settings_budget(db)
    if workspace_cap is not None:
        rows.append(workspace_cap)
    for b in rows:
        s = spent(db, b)
        out.append({"scope": b.scope, "scope_key": b.scope_key, "period": b.period, "cap_usd": b.cap_usd,
                    "spent_usd": round(s, 4), "pct": round(100 * s / b.cap_usd, 1) if b.cap_usd else None,
                    "action": b.action, "hard": b.hard})
    return {"budgets": out, "at": datetime.now(timezone.utc).isoformat()}


# ---------------------------------------------------------------------------
# Block / run budget (block contract ``budget_usd``, preset ``caps.budget_usd``)
# ---------------------------------------------------------------------------

@dataclass
class StepBudget:
    """Spend cap for one block invocation. The workflow engine sets it around a step; the gateway checks
    ``spent + estimate`` before every provider call, so one call cannot push the block over its cap."""

    cap_usd: float
    spent_usd: float = 0.0
    label: str = "block"
    refused: int = 0

    def allows(self, estimate_usd: float) -> bool:
        return self.spent_usd + max(estimate_usd, 0.0) <= self.cap_usd + 1e-12

    @property
    def exceeded(self) -> bool:
        return self.spent_usd > self.cap_usd + 1e-12


_STEP_BUDGET: contextvars.ContextVar[StepBudget | None] = contextvars.ContextVar("llm_step_budget", default=None)


def current_step_budget() -> StepBudget | None:
    return _STEP_BUDGET.get()


@contextlib.contextmanager
def step_budget(cap_usd: float | None, *, label: str = "block"):
    """``with step_budget(0.02): ...`` — None means no cap (yields None)."""
    if cap_usd is None:
        yield None
        return
    sb = StepBudget(cap_usd=float(cap_usd), label=label)
    token = _STEP_BUDGET.set(sb)
    try:
        yield sb
    finally:
        _STEP_BUDGET.reset(token)


# One lock serializes all account liabilities AND per-scope reservations across processes.
_SPEND_LOCK = 74202690


def _money(value: float) -> float:
    import math
    if not math.isfinite(value) or value < 0:
        raise BudgetError("cost must be finite and nonnegative")
    return value


def _liability_minor(db: Session, fx_usd_eur: float, *, workspace: str | None = None) -> int:
    """Open reservations at their rounded-up estimates plus settled receipts rounded up once, on their total.

    Rounding every settled call up to a whole cent overstated cheap-model spend about tenfold (a $0.0004 receipt
    counted as EUR 0.01), which starved bulk extraction of budget without protecting anything: receipts are exact.
    Open and uncertain reservations still count at their conservative rounded-up estimate."""
    import math

    where = [SpendReservation.status.in_(("reserved", "uncertain"))]
    settled_where = [SpendReservation.status == "settled"]
    if workspace is not None:
        where.append(SpendReservation.workspace_id == workspace)
        settled_where.append(SpendReservation.workspace_id == workspace)
    conn = db.connection()
    open_minor = int(conn.execute(select(func.coalesce(func.sum(SpendReservation.eur_minor), 0)).where(*where)).scalar_one())
    settled_eur = float(conn.execute(select(func.coalesce(func.sum(
        SpendReservation.cost_usd * SpendReservation.fx_usd_eur), 0.0)).where(*settled_where)).scalar_one())
    return open_minor + math.ceil(settled_eur * 100 - 1e-9)


def _deployment_cap_minor() -> int:
    import os

    # Honor the stricter limit when upgrading an existing deployment.
    return min(10000, int(os.getenv("DEPLOYMENT_CAP_EUR_MINOR", "10000")),
               int(os.getenv("TAKE_HOME_CAP_EUR_MINOR", "10000")))


def reserve(db: Session, *, estimate_usd: float, ref: dict, category: str = "llm",
            fx_usd_eur: float = 1.0, receipt: str | None = None) -> SpendReservation:
    import math
    import os

    amount = _money(estimate_usd)
    if not math.isfinite(fx_usd_eur) or fx_usd_eur <= 0:
        raise BudgetError("a positive USD/EUR conversion rate is required")
    db.execute(text("select pg_advisory_xact_lock(:key)"), {"key": _SPEND_LOCK})
    ensure_hard_budgets(db)
    decision = check(db, ref, amount)
    if decision.action:
        raise BudgetError(f"{decision.action}: {decision.budget.scope} budget reached")
    # Round UP to minor units, including pending and uncertain charges.
    minor = math.ceil(amount * fx_usd_eur * 100 - 1e-12)
    # The deployment ceiling must not be multiplied by creating workspaces.
    # Use this transaction's connection so pending reservations are included.
    liability = _liability_minor(db, fx_usd_eur)
    legacy_usd = float(db.connection().execute(select(func.coalesce(func.sum(LLMCall.cost_usd), 0)).where(
        LLMCall.spend_id.is_(None))).scalar_one())
    liability += math.ceil(legacy_usd * fx_usd_eur * 100 - 1e-12)
    cap = _deployment_cap_minor()
    routine_limit = max(0, cap - min(1500, int(os.getenv("SPEND_CONTINGENCY_EUR_MINOR", "1500"))))
    if category in ("hosting", "fixed_commitment"):
        routine_limit = cap
    if cap < 0 or liability + minor > routine_limit:
        raise BudgetError("total deployment EUR budget reached")
    row = SpendReservation(id=new_id("spend"), category=category, ref=dict(ref), estimate_usd=amount,
                           eur_minor=minor, fx_usd_eur=fx_usd_eur, receipt=receipt, status="reserved")
    db.add(row)
    db.flush()
    return row


def settle(db: Session, reservation_id: str, *, cost_usd: float | None = None,
           uncertain: bool = False, receipt: str | None = None) -> SpendReservation:
    import math

    db.execute(text("select pg_advisory_xact_lock(:key)"), {"key": _SPEND_LOCK})
    row = db.execute(select(SpendReservation).where(SpendReservation.id == reservation_id)
                     .with_for_update()).scalar_one()
    if row.status == "settled":
        if cost_usd is not None and row.cost_usd != cost_usd:
            raise BudgetError("settled receipt is immutable")
        return row
    if uncertain:
        row.status = "uncertain"
    elif cost_usd is not None:
        row.cost_usd = _money(cost_usd)
        row.eur_minor = math.ceil(row.cost_usd * row.fx_usd_eur * 100 - 1e-12)
        row.status, row.settled_at = "settled", now()
        row.original_amount = row.cost_usd
    else:
        raise BudgetError("settlement requires actual cost or an uncertain liability")
    row.receipt = receipt or row.receipt
    db.flush()
    return row


def total_spend(db: Session) -> dict:
    from infra.workspace import workspace_id
    rows = list(db.execute(select(SpendReservation)).scalars())
    db.check_scope()
    uncertain = db.connection().execute(select(
        func.coalesce(func.sum(case((SpendReservation.status.in_(("reserved", "uncertain")), SpendReservation.eur_minor), else_=0)), 0)
    ).where(SpendReservation.workspace_id == workspace_id())).scalar_one()
    liability = _liability_minor(db, 1.0, workspace=workspace_id())
    return {"currency": "EUR", "cap_minor": _deployment_cap_minor(),
            "liability_minor": liability, "uncertain_minor": uncertain,
            "entries": [{"id": r.id, "category": r.category, "status": r.status, "eur_minor": r.eur_minor,
                         "receipt": r.receipt} for r in rows]}
