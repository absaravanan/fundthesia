"""Admin Usage & Cost routes; no prompts, responses, receipts, or foreign private identifiers."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, text

from api.common import parse_as_of
from db.base import SessionLocal
from db.llm_models import Budget, LLMCall, UsageSettings
from db.types import now, sha256
from services import audit
from services.auth import Principal
from services.auth.permissions import permission
from services.llm import budget, usage

router = APIRouter(prefix="/admin/usage", tags=["admin"])
Mode = Literal["all", "live", "demo", "replay", "cache_only", "unknown"]
Dimension = Literal["provider", "model", "family", "agent", "workflow", "step", "source", "run_id", "prompt_ref", "activity_mode", "outcome"]


def admin(p: Principal = Depends(permission("console:view_usage"))):
    if p.role != "admin":
        raise HTTPException(403, "Workspace admin access required")
    return p


def manager(p: Principal = Depends(permission("console:manage_usage"))):
    if p.role != "admin" or p.read_only:
        raise HTTPException(403, "Writable workspace admin access required")
    return p


def bounds(days, start, end, as_of):
    for value in (start, end):
        if value is not None and value.tzinfo is None:
            raise HTTPException(422, "Custom dates must include a timezone")
    try:
        return usage.window(days, start, end, parse_as_of(as_of))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("")
def overview(days: int = Query(7, ge=1, le=366), start: datetime | None = None, end: datetime | None = None,
             mode: Mode = "all", as_of: str | None = None, p: Principal = Depends(admin)):
    start, end = bounds(days, start, end, as_of)
    with SessionLocal() as db:
        return usage.overview(db, start, end, mode)


@router.get("/calls")
def calls(days: int = Query(7, ge=1, le=366), start: datetime | None = None, end: datetime | None = None,
          mode: Mode = "all", as_of: str | None = None, dimension: Dimension | None = None, key: str | None = None,
          offset: int = Query(0, ge=0, le=10000000), limit: int = Query(25, ge=1, le=100),
          p: Principal = Depends(admin)):
    start, end = bounds(days, start, end, as_of)
    cond = usage.predicates(start, end, mode)
    if dimension:
        col = usage.DIMENSIONS[dimension]
        cond.append(col.is_(None) if key is None else col == key)
    with SessionLocal() as db:
        total = db.scalar(select(func.count()).select_from(LLMCall).where(*cond))
        rows = db.scalars(select(LLMCall).where(*cond).order_by(LLMCall.ts.desc(), LLMCall.id).offset(offset).limit(limit))
        fields = ("id", "ts", "model", "role", "agent", "workflow", "step", "source", "run_id", "prompt_ref", "batch_id",
                  "input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens", "cost_usd", "cost_source",
                  "cache_hit", "outcome", "latency_ms", "activity_mode", "usage_observed", "price_snapshot")
        return {"total": total, "items": [{key: getattr(r, key) for key in fields} for r in rows]}


@router.get("/settings")
def settings(p: Principal = Depends(admin)):
    with SessionLocal() as db:
        return usage.settings(db)


class Preferences(BaseModel):
    alerts_enabled: bool
    alert_percent: int = Field(ge=1, le=100)


@router.put("/settings")
def save_settings(body: Preferences, as_of: str | None = None, p: Principal = Depends(manager)):
    if as_of:
        raise HTTPException(409, "Settings cannot be edited in replay mode")
    with SessionLocal() as db:
        db.execute(text("select pg_advisory_xact_lock(:key)"), {"key": int(sha256(f"usage:{p.workspace_id}")[:15], 16)})
        row = db.get(UsageSettings, "usage")
        if row is None:
            row = UsageSettings(id="usage")
            db.add(row)
        row.alerts_enabled, row.alert_percent, row.updated_at = body.alerts_enabled, body.alert_percent, now()
        audit.record(db, actor=p.actor, action="usage.settings", detail=body.model_dump(), surface="ui")
        db.commit()
        return usage.settings(db)


class Cap(BaseModel):
    scope: Literal["global", "workflow", "agent", "source"] = "global"
    scope_key: str = Field(default="*", min_length=1, max_length=200)
    period: Literal["day", "month", "total"] = "month"
    cap_usd: float = Field(ge=0, allow_inf_nan=False)
    action: Literal["skip_llm", "hold", "degrade"] = "skip_llm"
    degrade_to: str | None = Field(default=None, max_length=200)

    @field_validator("scope_key")
    @classmethod
    def clean_key(cls, value):
        if not value.strip():
            raise ValueError("Scope key cannot be blank")
        return value.strip()


@router.put("/budgets")
def save_budget(body: Cap, as_of: str | None = None, p: Principal = Depends(manager)):
    if as_of:
        raise HTTPException(409, "Budgets cannot be edited in replay mode")
    if body.scope == "global" and body.scope_key != "*":
        raise HTTPException(422, "Global budgets use scope key *")
    with SessionLocal() as db:
        # Serialize edits with paid dispatch so concurrent updates cannot lose a stricter cap.
        db.execute(text("select pg_advisory_xact_lock(:key)"), {"key": budget._SPEND_LOCK})
        existing = db.scalar(select(Budget).where(Budget.scope == body.scope, Budget.scope_key == body.scope_key, Budget.period == body.period))
        if existing is not None and existing.hard and (body.action != existing.action or body.degrade_to != existing.degrade_to):
            raise HTTPException(422, "Hard budget enforcement cannot be changed")
        if body.action == "degrade":
            from services.llm.gateway import resolve_for
            try:
                resolve_for(body.degrade_to or "", tier=p.role)
            except (ValueError, KeyError) as exc:
                raise HTTPException(422, "Choose an available model profile") from exc
        try:
            row = budget.set_budget(db, **body.model_dump(), actor_role=p.role)
        except budget.BudgetError as exc:
            raise HTTPException(422, str(exc)) from exc
        audit.record(db, actor=p.actor, action="usage.budget", target=row.id, detail=body.model_dump(), surface="ui")
        db.commit()
        return usage.settings(db)
