"""One policy layer behind all surfaces (agent tool, API route, MCP tool, background task): authz, tier, read-only
users, operation budget, HITL for side effects, and an audit row per call. An agent acting for a user can do no
more than that user.

Budget gate: costly operations carry an estimate (``OP_COST_USD``; ``bg_spawn`` by kind / its own ``budget_usd``).
A call is refused when the estimate exceeds the per-call cap or would take the acting user over the daily cap.
Spend is the sum of ``est_usd`` on today's successful audit rows for that user, so the ledger is the audit log.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Float, cast, func, or_, select

from db.base import SessionLocal
from infra.workspace import principal_scoped
from services import audit
from services.agents_v2 import tiers
from services.agents_v2.tools.base import ToolContext, ToolError, ToolSpec

# minimum user role per tool family / write
ROLE_FOR_WRITE = {"action": "analyst", "config": "analyst", "connector": "operator", "workflow": "operator",
                  "schedule": "operator", "bg": "analyst"}
ROLE_OVERRIDES = {"config_publish": "operator", "config_rollback": "operator", "action_register_write": "operator",
                  "action_start_trial": "operator"}
# HITL that depends on the arguments (``bg_spawn`` of a sandboxed command always needs approval)
HITL_WHEN: dict[str, Callable[[dict[str, Any]], bool]] = {"bg_spawn": lambda a: (a or {}).get("kind") == "cmd"}

# Argument-dependent refusals decided before HITL (never ask a user to approve what the caller may not do)
DENY_WHEN: dict[str, Callable[[dict[str, Any], ToolContext], str | None]] = {
    "bg_spawn": lambda a, c: ("cmd tasks need the operator tier and role (and approval)"
                              if (a or {}).get("kind") == "cmd" and (c.tier != "operator"
                                                                     or not c.principal.at_least("operator"))
                              else None),
}

# Operation budget (estimates in USD; overridable per deployment)
OP_COST_USD: dict[str, float] = {"workflow_run": 0.50, "connector_run": 0.05, "schedule_run_now": 0.50,
                                 "action_request_deep_dive": 1.00, "config_test": 0.10, "workflow_plan_run": 0.75,
                                 "block_compile": 0.25, "block_repair": 0.25}
BG_KIND_COST_USD = {"tool": 0.02, "workflow": 0.50, "agent": 0.30, "cmd": 0.05}


def per_call_cap() -> float:
    return float(os.getenv("OP_BUDGET_PER_CALL_USD", "2.0"))


def user_day_cap() -> float:
    return float(os.getenv("OP_BUDGET_USER_DAY_USD", "5.0"))


class Denied(ToolError):
    def __init__(self, message: str):
        super().__init__(message, code="denied", retry="never")


class OverBudget(ToolError):
    def __init__(self, message: str):
        super().__init__(message, code="budget", retry="later")


class NeedsApproval(ToolError):
    def __init__(self, message: str, payload: dict[str, Any]):
        super().__init__(message, code="needs_approval", retry="later")
        self.payload = payload


@dataclass
class Decision:
    allowed: bool
    reason: str = ""
    hitl: bool = False


def decide(spec: ToolSpec, ctx: ToolContext, *, approved: bool = False, args: dict[str, Any] | None = None
           ) -> Decision:
    p = ctx.principal
    if ctx.depth > 0 and not spec.read_only:
        return Decision(False, "Specialists propose changes; the supervisor owns approved actions")
    if ctx.surface in ("tool", "bg") and not tiers.allowed(ctx.tier, spec, drafts=ctx.drafts):
        return Decision(False, f"tier {ctx.tier} may not call {spec.name}")
    if not spec.read_only:
        if p.read_only:
            return Decision(False, "read-only user (reviewer mode)")
        need = ROLE_OVERRIDES.get(spec.name) or ROLE_FOR_WRITE.get(spec.family, "operator")
        if not p.at_least(need):
            return Decision(False, f"{spec.name} needs role {need}; acting user is {p.role}")
    if ctx.surface == "mcp" and not (spec.mcp if spec.mcp is not None else spec.read_only):
        return Decision(False, f"{spec.name} is not exposed over MCP")
    if spec.name in DENY_WHEN and (why := DENY_WHEN[spec.name](args or {}, ctx)):
        return Decision(False, why)
    hitl = spec.hitl if spec.hitl is not None else not spec.read_only
    if spec.name in HITL_WHEN and HITL_WHEN[spec.name](args or {}):
        hitl = True
    return Decision(True, hitl=hitl and not approved)


# ---------------------------------------------------------------------------
# Budget gate
# ---------------------------------------------------------------------------


def estimate(name: str, args: dict[str, Any] | None, *, pack: str | None = None) -> float | None:
    """Cost estimate for a costly operation, or None for the free ones."""
    a = args or {}
    if name == "bg_spawn":
        requested = float(a.get("budget_usd") or 0.0)
        if not math.isfinite(requested) or requested < 0:
            raise ValueError("invalid budget")
        if a.get("kind") == "agent":
            try:
                from services.agents_v2 import spec as spec_mod

                return max(requested, float(spec_mod.load(str(a.get("target")), pack).budget_usd))
            except Exception:  # noqa: BLE001 - unknown agent: the handler refuses it
                return max(requested, BG_KIND_COST_USD["agent"])
        return max(requested, BG_KIND_COST_USD.get(str(a.get("kind")), 0.0))
    return OP_COST_USD.get(name)


def spent_today(user_id: str, *, now: datetime | None = None) -> float:
    from db.config_models import AuditLog

    day = (now or datetime.now(timezone.utc)).replace(hour=0, minute=0, second=0, microsecond=0)
    uid = user_id.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    est = cast(AuditLog.detail["est_usd"].astext, Float)
    with SessionLocal() as db:
        return float(db.connection().execute(
            select(func.coalesce(func.sum(est), 0.0)).where(
                AuditLog.ts >= day, AuditLog.outcome == "ok", AuditLog.action.like("op:%"),
                AuditLog.detail.has_key("est_usd"),  # noqa: W601 - JSONB operator
                or_(AuditLog.actor == f"user:{user_id}", AuditLog.actor.like(f"agent:%@user:{uid}", escape="\\")))
        ).scalar_one())


def check_budget(name: str, args: dict[str, Any] | None, ctx: ToolContext) -> tuple[float | None, str | None]:
    try:
        est = estimate(name, args, pack=ctx.pack)
    except (TypeError, ValueError, OverflowError):
        raise ToolError("invalid cost estimate", code="invalid_args", retry="change_request")
    if est is None:
        return None, None
    if not math.isfinite(est) or est < 0:
        raise ToolError("invalid cost estimate", code="invalid_args", retry="change_request")
    if est > per_call_cap():
        return est, f"{name} estimated ${est:.2f} exceeds the per-call cap ${per_call_cap():.2f}"
    if ctx.principal.user_id == "system":
        return est, None  # scheduled work is capped by the gateway's hard budgets, not the per-user cap
    spent = spent_today(ctx.principal.user_id)
    if spent + est > user_day_cap():
        return est, (f"{name} (est ${est:.2f}) would take user {ctx.principal.user_id} over the daily operation "
                     f"budget: ${spent:.2f} of ${user_day_cap():.2f} spent today")
    return est, None


@principal_scoped
async def invoke(name: str, args: dict[str, Any], ctx: ToolContext, *, approved: bool = False, approval_token: str | None = None) -> dict[str, Any]:
    """Authorise → budget → (HITL) → dispatch → audit. The same function serves tools, routes, MCP and bg tasks."""
    from services.agents_v2 import approvals
    from services.agents_v2.dispatcher import dispatch
    from services.agents_v2.scope import check as check_scope
    from services.agents_v2.tools.base import get
    check_scope(ctx, args)
    if approval_token:
        if not approvals.consume(approval_token, name, args, ctx.principal.user_id):
            raise Denied("approval is expired, consumed or does not match this request/resource")
        approved = True
    spec = get(name)
    from services.workspaces.capabilities import require_tool
    require_tool(spec.capability)
    d = decide(spec, ctx, approved=approved, args=args)
    detail = {"args": {k: (v if len(str(v)) < 300 else str(v)[:300]) for k, v in (args or {}).items()},
              "tier": ctx.tier, "run_id": ctx.run_id, "agent": ctx.agent_id}
    if not d.allowed:
        _audit(ctx, name, detail, "denied", d.reason)
        raise Denied(d.reason)
    est, over = check_budget(name, args, ctx)
    if est is not None:
        detail["est_usd"] = est
    if over:
        _audit(ctx, name, {**detail, "code": "budget"}, "denied", over)
        raise OverBudget(over)
    if name == 'portfolio_action':
        from fastapi import HTTPException

        from services.investments.chat_operations import preflight
        try:
            await preflight(ctx, args)
        except HTTPException as exc:
            raise Denied(str(exc.detail)) from exc
    if d.hitl:
        challenge = approvals.issue(name, args, ctx.principal.user_id,
                                    challenge_key=f"{ctx.thread_id}:{ctx.run_id}:{name}" if ctx.surface == "tool" else None)
        if ctx.surface == "tool":
            from langgraph.types import interrupt

            answer = interrupt({"type": "approval", "tool": name, "args": args, "actor": ctx.principal.actor, "approval_token": challenge,
                                **({"est_usd": est} if est is not None else {})})
            if isinstance(answer, dict) and answer.get('approved') is False:
                approvals.decline(challenge, ctx.principal.user_id)
                feedback = answer.get('feedback')
                feedback = feedback.strip()[:8000] if isinstance(feedback, str) else ''
                _audit(ctx, name, detail, 'denied', 'approval declined' + (': ' + feedback if feedback else ''))
                raise Denied('The user declined this exact proposal.' + (
                    ' Requested revision: ' + feedback + ' A revised proposal needs a fresh exact approval.' if feedback else ''))
            if not (isinstance(answer, dict) and answer.get("approved") and answer.get("approval_token") == challenge
                    and approvals.consume(challenge, name, args, ctx.principal.user_id)):
                _audit(ctx, name, detail, "denied", "approval refused")
                raise Denied("approval refused by the user")
        else:
            _audit(ctx, name, detail, "interrupted", "needs approval")
            raise NeedsApproval(f"{name} needs approval", {"tool": name, "args": args, "approval_token": challenge,
                                                         **({"est_usd": est} if est is not None else {})})
    check_scope(ctx, args)  # revalidate after an interrupt/resume or queue wait
    require_tool(spec.capability)
    try:
        out = await dispatch(name, args, ctx)
    except ToolError as exc:
        _audit(ctx, name, {**detail, "code": exc.code}, "error", str(exc))
        raise
    _audit(ctx, name, {**detail, "ev_id": out.get("ev_id")}, "ok", None)
    return out


def _audit(ctx: ToolContext, name: str, detail: dict, outcome: str, reason: str | None) -> None:
    with SessionLocal() as db:
        audit.record(db, actor=ctx.principal.actor, action=f"op:{name}", surface=ctx.surface, target=name,
                     detail={**detail, **({"reason": reason} if reason else {})}, outcome=outcome)
        db.commit()
