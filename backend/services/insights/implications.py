"""Second-order implications trigger (review §3.5 / §7 #5).

After ``route``, insights tiered critical/high that have an exposure path or a thesis impact get one
``exposure_analyst`` background agent task asking for second-order public-equity implications, citing sources.
It reuses the background-task runner that ``action_request_deep_dive`` uses (``services.background.runner.spawn``)
with ``kind="agent"``. Capped per run and per day, idempotent per insight revision, and a no-op in replay,
cache-only and private runs. It never changes routing, alerts or sends: it only enqueues research.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

AGENT = "exposure_analyst"
KEY_PREFIX = "implications:"
TRIGGER_TIERS = ("critical", "high")
DEFAULT_MAX_PER_RUN = 3
DEFAULT_MAX_PER_DAY = 10
DEFAULT_BUDGET_USD = 0.2


def eligible(ins: Any) -> bool:
    return (ins is not None and ins.tier in TRIGGER_TIERS and ins.change_kind != "retraction"
            and bool(ins.exposure_paths or ins.thesis_impacts))


def request_key(ins: Any) -> str:
    return f"{KEY_PREFIX}{ins.id}"


def brief(ins: Any) -> str:
    paths = [{k: p.get(k) for k in ("ticker", "edge_type", "direction", "held", "disclosed", "path") if p.get(k) is not None}
             for p in (ins.exposure_paths or [])[:8]]
    theses = [{k: t.get(k) for k in ("thesis", "pillar", "impact", "why") if t.get(k)} for t in (ins.thesis_impacts or [])[:6]]
    return (
        f"Second-order implications for listed equities.\n"
        f"Insight {ins.id} (tier {ins.tier}, type {ins.type}): {ins.claim}\n"
        f"Entities: {', '.join(ins.entities or []) or 'none'}\n"
        f"First-order exposure paths already mapped: {paths or 'none'}\n"
        f"Thesis impacts: {theses or 'none'}\n"
        f"Evidence ids: {', '.join((ins.evidence_ids or [])[:12]) or 'none'}\n\n"
        "Go beyond the first-order map: which suppliers, customers, competitors or substitutes of the mapped names "
        "(public equities) are affected second-order, through which mechanism, in which direction, and how strongly. "
        "Cite a source or graph evidence for every link; mark estimated links as estimated; say plainly when there is "
        "no defensible second-order link. Do not give price targets or trading instructions."
    )


def _blocked_reason(ctx: Any) -> str | None:
    from services.llm import gateway

    if ctx.params.get("implications") is False:
        return "disabled"
    if ctx.clock.is_replay:
        return "replay"
    if gateway.mode() == "cache_only":
        return "cache_only"
    if ctx.private:
        return "private"
    return None


def enqueued_since(db, since) -> int:
    from db.background_models import BackgroundTask

    return db.execute(select(func.count()).select_from(BackgroundTask).where(
        BackgroundTask.kind == "agent", BackgroundTask.target == AGENT, BackgroundTask.created_at >= since,
        BackgroundTask.args["__request_key__"].astext.like(f"{KEY_PREFIX}%"))).scalar_one()


def already(db, key: str) -> str | None:
    from db.background_models import BackgroundTask

    return db.scalar(select(BackgroundTask.id).where(BackgroundTask.kind == "agent", BackgroundTask.target == AGENT,
                                                     BackgroundTask.args["__request_key__"].astext == key).limit(1))


async def enqueue(ctx: Any, insight_ids: list[str]) -> dict[str, Any]:
    """Enqueue up to ``implications_max_per_run`` tasks (default 3) within ``implications_max_per_day`` (default 10).
    Returns the step-detail record: what was enqueued, skipped and why."""
    from db.insight_models import Insight
    from db.types import now, sha256

    reason = _blocked_reason(ctx)
    if reason:
        return {"skipped": reason, "enqueued": []}
    per_run = int(ctx.params.get("implications_max_per_run", DEFAULT_MAX_PER_RUN))
    per_day = int(ctx.params.get("implications_max_per_day", DEFAULT_MAX_PER_DAY))
    budget = min(float(ctx.params.get("implications_budget_usd", DEFAULT_BUDGET_USD)), 2.0)
    with ctx.session() as db:
        rows = [db.get(Insight, i) for i in dict.fromkeys(insight_ids or [])]
        candidates = sorted((r for r in rows if eligible(r)), key=lambda r: (TRIGGER_TIERS.index(r.tier), r.id))
        todo = [(r.id, request_key(r), brief(r)) for r in candidates]
        day_used = enqueued_since(db, now() - timedelta(days=1))
        existing = {key: tid for _, key, _ in todo if (tid := already(db, key))}
    record: dict[str, Any] = {"eligible": len(todo), "enqueued": [], "skipped": [], "day_used_before": day_used,
                              "caps": {"per_run": per_run, "per_day": per_day}}
    if not todo:
        return record
    from infra.workspace import current_scope
    from services.auth import Principal
    from services.background.runner import BackgroundError, spawn

    scope = current_scope()
    principal = Principal(user_id="system", role="analyst", audiences=("investment",), workspace_id=scope.workspace_id)
    for iid, key, text in todo:
        if key in existing:
            record["skipped"].append({"insight_id": iid, "reason": "already_enqueued", "task_id": existing[key]})
            continue
        if len(record["enqueued"]) >= per_run:
            record["skipped"].append({"insight_id": iid, "reason": "run_cap"})
            continue
        if day_used + len(record["enqueued"]) >= per_day:
            record["skipped"].append({"insight_id": iid, "reason": "day_cap"})
            continue
        try:
            tid = await spawn(kind="agent", target=AGENT, args={"brief": text, "insight_id": iid},
                              spawned_by=f"workflow:{ctx.run_id}", principal=principal, tier="analyst",
                              via="insights.route:implications", budget_usd=budget, pack=getattr(ctx.view, "pack", None),
                              clock=ctx.clock, idempotency_key=key, request_hash=sha256([AGENT, key, "v1"]))
        except BackgroundError as exc:
            record["skipped"].append({"insight_id": iid, "reason": f"refused: {exc}"[:200]})
            continue
        record["enqueued"].append({"insight_id": iid, "task_id": tid})
    return record
