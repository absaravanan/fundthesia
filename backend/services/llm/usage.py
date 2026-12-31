"""Admin usage projections. Workspace accounting is numeric-only; attribution stays privacy scoped."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, select

from db.llm_models import Budget, LLMCall, SpendReservation, UsageSettings
from infra.workspace import workspace_id
from services.llm import budget

DIMENSIONS = {k: getattr(LLMCall, k) for k in ("model", "family", "agent", "workflow", "step", "source", "run_id", "prompt_ref", "activity_mode", "outcome")}
DIMENSIONS["provider"] = case((LLMCall.batch_id.is_not(None), "anthropic"),
    (LLMCall.model.like("fake%/%"), "fake"), else_=LLMCall.settings["provider"].astext)
SUCCESS = ("ok", "repaired")
PAID_FAILURES = ("repair", "error", "abstain", "truncated", "schema", "stale_execution", "provider_error")


def window(days=7, start=None, end=None, as_of=None):
    at = as_of or datetime.now(timezone.utc)
    end = min(end or at, at)
    start = start or (end.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1))
    if start >= end or end - start > timedelta(days=366):
        raise ValueError("Choose a range of 1–366 days ending after its start")
    return start, end


def predicates(start, end, mode="all"):
    conditions = [LLMCall.ts >= start, LLMCall.ts < end]
    if mode != "all":
        conditions.append(LLMCall.activity_mode.is_(None) if mode == "unknown" else LLMCall.activity_mode == mode)
    return conditions


def metrics():
    def total(expr, name):
        return func.coalesce(func.sum(expr), 0).label(name)
    return [func.count().label("calls"), total(LLMCall.cost_usd, "cost_usd"),
            *[total(getattr(LLMCall, key), key) for key in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens", "latency_ms")],
            total(case((LLMCall.cache_hit.is_(True), 1), else_=0), "cache_hits"),
            total(case((LLMCall.outcome.in_(SUCCESS), 1), else_=0), "successes"),
            total(case((LLMCall.outcome.in_(PAID_FAILURES), LLMCall.cost_usd), else_=0), "failure_cost_usd"),
            total(case((LLMCall.cost_source == "provider", LLMCall.cost_usd), else_=0), "provider_cost_usd"),
            total(case((LLMCall.cost_source == "price_table", LLMCall.cost_usd), else_=0), "estimated_cost_usd"),
            total(case((LLMCall.usage_observed.is_(None), 1), else_=0), "legacy_calls"),
            total(case((LLMCall.activity_mode.is_(None), 1), else_=0), "unknown_mode_calls"),
            total(case((LLMCall.usage_observed.is_(False) & LLMCall.cache_hit.is_(False), 1), else_=0), "missing_usage_calls")]


def numbers(row):
    out = dict(row)
    out["tokens"] = out["input_tokens"] + out["output_tokens"]
    out["success_rate"] = out["successes"] / out["calls"] if out["calls"] else None
    out["cost_per_success"] = out["cost_usd"] / out["successes"] if out["successes"] else None
    out["avg_latency_ms"] = out["latency_ms"] / out["calls"] if out["calls"] else None
    return out


def aggregate(db, start, end, mode="all", *, accounting=False):
    query = select(*metrics()).where(*predicates(start, end, mode))
    if accounting:
        # Same numeric-only accounting boundary as budget.spent; never bypass privacy for labels/identifiers.
        db.check_scope()
        query = query.where(LLMCall.workspace_id == workspace_id())
        row = db.connection().execute(query).mappings().one()
    else:
        row = db.execute(query).mappings().one()
    return numbers(row)


def groups(db, start, end, dimension, mode="all"):
    col = DIMENSIONS[dimension]
    query = select(col.label("key"), *metrics()).where(*predicates(start, end, mode)).group_by(col)
    rows = [numbers(r) for r in db.execute(query).mappings()]
    return sorted(rows, key=lambda r: (-r["cost_usd"], str(r["key"])))


def ledger(db, start, end):
    """Reservations are the authority; call costs only fill pre-reservation history."""
    db.check_scope()
    conn = db.connection()
    cond = [SpendReservation.workspace_id == workspace_id(), SpendReservation.created_at >= start,
            SpendReservation.created_at < end, SpendReservation.category.in_(("llm", "llm_batch"))]
    def amount(status, col):
        return float(conn.execute(select(func.coalesce(func.sum(col), 0)).where(*cond, SpendReservation.status == status)).scalar_one())
    settled = amount("settled", SpendReservation.cost_usd)
    reserved = amount("reserved", SpendReservation.estimate_usd)
    uncertain = amount("uncertain", SpendReservation.estimate_usd)
    legacy = float(conn.execute(select(func.coalesce(func.sum(LLMCall.cost_usd), 0)).where(
        LLMCall.workspace_id == workspace_id(), LLMCall.ts >= start, LLMCall.ts < end, LLMCall.spend_id.is_(None))).scalar_one())
    return {"recorded_cost_usd": settled + legacy, "settled_usd": settled, "legacy_usd": legacy,
            "reserved_usd": reserved, "uncertain_usd": uncertain, "committed_usd": settled + legacy + reserved + uncertain}


def overview(db, start, end, mode="all"):
    duration = end - start
    totals = aggregate(db, start, end, mode, accounting=True)
    previous = aggregate(db, start - duration, start, mode, accounting=True)
    visible = aggregate(db, start, end, mode)
    # Dates + numeric totals only, including all owners in this workspace.
    day = func.date_trunc("day", LLMCall.ts).label("day")
    db.check_scope()
    trend = db.connection().execute(select(day, *metrics()).where(LLMCall.workspace_id == workspace_id(),
        *predicates(start, end, mode)).group_by(day).order_by(day)).mappings()
    daily = {r["day"].date().isoformat(): numbers(r) for r in trend}
    series = []
    d = start.replace(hour=0, minute=0, second=0, microsecond=0)
    while d < end:
        key = d.date().isoformat()
        series.append({"day": key, **daily.get(key, {"cost_usd": 0, "tokens": 0, "calls": 0})})
        d += timedelta(days=1)
    from db.workflow_models import WorkflowRun
    completed = select(WorkflowRun.id).where(WorkflowRun.status == "succeeded", WorkflowRun.ended_at >= start,
        WorkflowRun.ended_at < end)
    call_mode = predicates(start, end, mode)[2:]
    run_costs = select(LLMCall.run_id, func.sum(LLMCall.cost_usd).label("cost")).where(
        LLMCall.run_id.in_(completed), LLMCall.ts < end, *call_mode).group_by(LLMCall.run_id).subquery()
    outputs = db.execute(select(func.count(), func.coalesce(func.sum(run_costs.c.cost), 0)).select_from(run_costs)).one()
    research = {"completed_runs": outputs[0], "cost_usd": float(outputs[1]),
                "cost_per_completed_run": float(outputs[1])/outputs[0] if outputs[0] else None}
    all_groups = {key: groups(db, start, end, key, mode) for key in DIMENSIONS}
    old_models = {r["key"]: r for r in groups(db, start - duration, start, "model", mode)}
    insights = []
    def insight(title, detail, action, dimension=None, key=None):
        insights.append({"title": title, "detail": detail, "action": action, "dimension": dimension, "key": key})
    if visible["failure_cost_usd"]:
        insight("Paid failures and repairs", f"${visible['failure_cost_usd']:.4f} went to repair attempts or unsuccessful responses.",
                "Inspect outcomes and fix recurring validation, truncation, or provider failures.", "outcome", None)
    models = all_groups["model"]
    if models:
        top = models[0]
        insight("Largest visible cost driver", f"{top['key']} accounts for ${top['cost_usd']:.4f} across {top['calls']} calls.",
                "Review its costly runs; compare a cheaper model against the same quality evaluations before switching.", "model", top["key"])
        increases = [(r["cost_usd"] - old_models.get(r["key"], {}).get("cost_usd", 0), r) for r in models]
        delta, row = max(increases, key=lambda pair: pair[0])
        if delta > 0:
            insight("Largest model spending increase", f"{row['key']} increased by ${delta:.4f} versus the preceding equal-length period.",
                    "Check whether call volume or tokens per call increased.", "model", row["key"])
    if visible["cache_hits"]:
        insight("Application cache reuse", f"{visible['cache_hits']} calls reused saved results at zero additional provider cost.",
                "Keep stable prompts and inputs reusable. Avoided dollar cost is unknown without a comparable paid call.")
    discounted = db.execute(select(
        func.coalesce(func.sum(LLMCall.cached_tokens * (
            LLMCall.price_snapshot["input"].as_float() - LLMCall.price_snapshot["cached_input"].as_float()) *
            LLMCall.price_snapshot["batch_multiplier"].as_float() / 1e6), 0)
    ).where(*predicates(start, end, mode), LLMCall.price_snapshot.is_not(None))).scalar_one()
    if discounted > 0:
        insight("Estimated provider cache savings", f"${discounted:.4f} saved versus uncached input rates for calls with recorded rate snapshots.",
                "Estimate covers visible rate-priced calls only, not provider invoices or application cache hits.")
    if any(r["calls"] >= 3 for r in all_groups["workflow"] if r["key"]):
        insight("Review batch opportunities", "Repeated workflow calls may be candidates for batch execution when delivery can wait.",
                "Check provider support, deadlines, and quality evaluations; no savings are assumed before eligibility is verified.", "workflow", None)
    if visible["cached_tokens"]:
        insight("Provider prompt cache", f"{visible['cached_tokens']:,} input tokens used provider caching.",
                "Keep repeated prompt prefixes stable; inspect recorded rates for the estimated discount.")
    old_prompts = {r["key"]: r for r in groups(db, start-duration, start, "prompt_ref", mode)}
    for row in all_groups["prompt_ref"]:
        old = old_prompts.get(row["key"])
        if old and old["calls"] >= 3 and row["calls"] >= 3 and old["input_tokens"]:
            ratio = (row["input_tokens"]/row["calls"]) / (old["input_tokens"]/old["calls"])
            if ratio >= 1.25:
                insight("Growing prompt context", f"{row['key']}: average input tokens rose {(ratio-1)*100:.0f}% for this prompt version.",
                        "Inspect repeated history and retrieval volume before reducing context.", "prompt_ref", row["key"])
    if totals["legacy_calls"] or totals["missing_usage_calls"]:
        insight("Usage coverage gaps", f"{totals['legacy_calls']} historical calls lack collection provenance; {totals['missing_usage_calls']} calls lack observed token usage.",
                "Treat token totals as recorded usage, not a complete provider invoice.")
    month_start = end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    month_ledger = ledger(db, month_start, end)
    elapsed = (end - month_start).total_seconds()
    forecast = month_ledger["recorded_cost_usd"] / elapsed * (next_month-month_start).total_seconds() if elapsed >= 86400 else None
    current_limits = [cap for cap in settings(db)["budgets"] if cap["scope"] == "global"]
    tightest = min(current_limits, key=lambda cap: cap["cap_usd"] - cap["spent_usd"]) if current_limits else None
    remaining = {"remaining_usd": max(0, tightest["cap_usd"] - tightest["spent_usd"]),
                 "period": tightest["period"], "hard": tightest["hard"]} if tightest else None
    return {"budget_remaining": remaining, "start": start, "end": end, "mode": mode, "totals": totals, "previous": previous, "visible_totals": visible,
            "private_calls": max(0, totals["calls"] - visible["calls"]), "daily": series,
            "groups": all_groups, "research": research, "insights": insights, "ledger": ledger(db, start, end),
            "month": {**month_ledger, "forecast_usd": forecast, "start": month_start,
                      "assumption": "All activity modes; recorded month-to-date cost at a constant daily rate. Pending charges excluded."}}


def settings(db, at=None):
    at = at or datetime.now(timezone.utc)
    prefs = db.get(UsageSettings, "usage")
    caps = list(db.scalars(select(Budget).where(Budget.visibility == "workspace")))
    projected = budget.workspace_settings_budget(db)
    if projected is not None:
        caps.append(projected)
    return {"alerts_enabled": prefs.alerts_enabled if prefs else True, "alert_percent": prefs.alert_percent if prefs else 80,
            "budgets": [{"id": b.id, "scope": b.scope, "scope_key": b.scope_key, "period": b.period,
                         "cap_usd": b.cap_usd, "action": b.action, "degrade_to": b.degrade_to, "hard": b.hard,
                         "spent_usd": budget.spent(db, b, at), "from_workspace_settings": b is projected} for b in caps]}


def send_budget_alerts(db, at):
    """Called by the existing five-minute watchdog; deduped per budget and period."""
    from infra.notifications import notify
    from services.workflow.clock import CURRENT_CLOCK
    clock = CURRENT_CLOCK.get()
    if clock and clock.is_replay:
        return 0
    config = settings(db, at)
    if not config["alerts_enabled"]:
        return 0
    sent = 0
    for cap in config["budgets"]:
        if cap["scope"] != "global":
            continue  # never put private agent/run/source identifiers into shared notifications
        amount, limit = cap["spent_usd"], cap["cap_usd"]
        if amount <= 0 or amount < limit * config["alert_percent"] / 100:
            continue
        period = budget.period_start(cap["period"], at)
        level = 100 if amount >= limit else config["alert_percent"]
        sent += bool(notify("Workspace budget alert", f"${amount:.2f} committed against the ${limit:.2f} {cap['period']} budget ({level}% threshold).",
            kind="failure", severity="warning", audience="admins", source_kind="usage", source_ref=cap["id"],
            data={"href": "/admin/usage"}, dedupe_key=f"usage:{cap['id']}:{period}:{level}", db=db))
    return sent
