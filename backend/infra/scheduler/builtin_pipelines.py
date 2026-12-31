"""Generic pipelines every deployment gets."""

from __future__ import annotations

from typing import Any

from infra.scheduler.pipelines import RunContext, register_pipeline


@register_pipeline(
    "connectors.sync_tagged",
    description="Sync every enabled connection that has all the given tags (or all, if none given).",
    params_schema={
        "type": "object",
        "properties": {
            "tags": {"type": "array", "items": {"type": "string"}, "title": "Tags"},
            "categories": {
                "type": "array",
                "items": {"type": "string", "enum": ["source", "web", "database"]},
                "title": "Categories",
            },
        },
    },
    queue="connectors",
)
async def sync_tagged(ctx: RunContext, *, tags: list[str] | None = None, categories: list[str] | None = None) -> dict[str, Any]:
    import asyncio

    from db.base import SessionLocal
    from db.platform_models import Connection
    from infra.connectors.runtime import sync_connection

    def _ids():
        db = SessionLocal()
        try:
            q = db.query(Connection).filter(Connection.is_enabled.is_(True), Connection.category != "mcp")
            if categories:
                q = q.filter(Connection.category.in_(categories))
            rows = q.all()
            return [r.connection_id for r in rows if set(tags or []) <= set(r.tags or [])]
        finally:
            db.close()

    results: dict[str, Any] = {}
    for cid in await asyncio.to_thread(_ids):
        try:
            res = await sync_connection(cid, trigger="schedule", schedule_run_id=ctx.run_id)
            results[cid] = {k: res.get(k) for k in ("status", "fetched", "new", "updated")}
        except Exception as exc:  # one bad source must not stop the rest
            results[cid] = {"status": "failed", "error": str(exc)[:500]}
        ctx.log("sync", connection_id=cid, **results[cid])
    failed = [c for c, r in results.items() if r.get("status") == "failed"]
    names = await asyncio.to_thread(_names, list(results))
    fetched = sum(int(r.get("fetched") or 0) for r in results.values())
    new = sum(int(r.get("new") or 0) for r in results.values())
    updated = sum(int(r.get("updated") or 0) for r in results.values())
    scope = ", ".join(tags or []) or "all sources"
    return {
        "connections": results,
        "failed": failed,
        "fetched": fetched,
        "new": new,
        "has_findings": bool(new or failed),
        # Rendered by the Inbox when the schedule's notify settings post this run.
        "notification": {
            "title": f"{new} new item{'s' if new != 1 else ''} from {len(results)} source{'s' if len(results) != 1 else ''} ({scope})",
            "body": (f"**{len(failed)} source(s) failed** and will be retried on the next run." if failed else ""),
            "kind": "insight" if new else "report",
            "severity": "warning" if failed else ("success" if new else "info"),
            "data": {
                "metrics": [
                    {"label": "Sources", "value": len(results)},
                    {"label": "Fetched", "value": fetched},
                    {"label": "New", "value": new, "delta": f"+{new}" if new else None},
                    {"label": "Updated", "value": updated},
                    {"label": "Failed", "value": len(failed)},
                ],
                "table": {
                    "columns": ["Source", "Status", "Fetched", "New", "Updated"],
                    "rows": [
                        [names.get(cid, cid[:8]), r.get("status"), r.get("fetched", 0), r.get("new", 0), r.get("updated", 0)]
                        for cid, r in results.items()
                    ],
                },
                "links": [{"label": "Open Connectors", "url": "#/admin/connectors"}],
                "tags": list(tags or []),
            },
        },
    }


def _names(ids: list[str]) -> dict[str, str]:
    from db.base import SessionLocal
    from db.platform_models import Connection

    db = SessionLocal()
    try:
        return {c.connection_id: c.name for c in db.query(Connection).filter(Connection.connection_id.in_(ids))}
    finally:
        db.close()


@register_pipeline("platform.watchdog", description="Raise alerts for quiet sources and failing schedules/connections.")
async def watchdog(ctx: RunContext) -> dict[str, Any]:
    import asyncio

    from infra.scheduler.health import run_watchdog

    return await asyncio.to_thread(run_watchdog)


@register_pipeline("platform.housekeeping", description="Prune old job rows, expired idempotency keys and old raw payloads.")
async def housekeeping(ctx: RunContext, *, keep_jobs_days: int = 14, keep_raw_days: int = 180) -> dict[str, Any]:
    import asyncio

    from infra.scheduler.health import prune

    return await asyncio.to_thread(prune, keep_jobs_days, keep_raw_days)
