"""Resource checks shared by API, MCP, tools, references and background executions."""
from __future__ import annotations

from sqlalchemy import select

from db.auth_models import User
from db.base import SessionLocal
from db.config_models import ConfigObject
from db.data_models import Evidence
from db.insight_models import Insight
from services.agents_v2.tools.base import ToolError


def allowed_pack(principal, pack: str) -> bool:
    scopes = set(principal.scopes or ())
    if principal.user_id == "system" or (principal.at_least("admin") and not scopes):
        return True
    packs = {s.removeprefix("pack:") for s in scopes if s.startswith("pack:")}
    if not packs:
        # Catalogs are configuration inside a workspace, not a second tenancy
        # boundary. Only an explicit legacy tool-scope grant restricts catalogs.
        return True
    return pack in packs or "*" in packs


def check(ctx, args: dict) -> None:
    from db.background_models import BackgroundTask
    from db.workflow_models import WorkflowRun

    def deny(message):
        from services.agents_v2.policy import Denied
        raise Denied(message)

    if not allowed_pack(ctx.principal, ctx.pack) or not allowed_pack(ctx.principal, args.get("pack") or ctx.pack):
        deny("pack outside principal scope")
    if args.get("audience") and args["audience"] not in ctx.principal.audiences and ctx.principal.user_id != "system":
        deny("audience outside principal scope")
    with SessionLocal() as db:
        from db.workspace_models import Workspace
        workspace = db.get(Workspace, ctx.principal.workspace_id)
        if workspace is None or workspace.status != "active" or not workspace.runtime_ready:
            deny("workspace runtime is unavailable")
        # Recheck actual user restrictions whenever a stored principal is used by queued work.
        user = db.get(User, ctx.principal.user_id)
        if user is not None:
            from fastapi import HTTPException

            from services.auth import Principal, workspace_principal
            try:
                fresh = workspace_principal(db, Principal(user.user_id, "viewer", read_only=user.read_only), ctx.principal.workspace_id)
            except HTTPException:
                deny("principal no longer has workspace access")
            if fresh.read_only and not ctx.principal.read_only:
                deny("principal permissions changed; renew the execution context")
            if not fresh.at_least(ctx.principal.role):
                deny("principal role changed; renew the execution context")
            from services.auth import scopes_narrowed
            if not set(ctx.principal.audiences) <= set(fresh.audiences) or scopes_narrowed(ctx.principal.scopes, fresh.scopes):
                deny("principal grants changed; renew the execution context")
        for key, value in args.items():
            if key in ("insight_id", "draft_id") and isinstance(value, str):
                row = db.get(Insight, value)
                if row is not None and (not allowed_pack(ctx.principal, row.pack) or not ctx.clock.visible(row)):
                    deny("insight outside pack or clock scope")
            if key in ("draft_ids", "draft_id"):
                ids = [value] if isinstance(value, str) else value or []
                for row in db.execute(select(ConfigObject).where(ConfigObject.id.in_(ids))).scalars():
                    if not allowed_pack(ctx.principal, row.pack):
                        deny("config outside pack scope")
            if key == "task_id" and isinstance(value, str):
                task = db.get(BackgroundTask, value)
                if task and task.user_id != ctx.principal.user_id and not ctx.principal.at_least("admin"):
                    deny("task belongs to another principal")
            if key == "run_id" and isinstance(value, str):
                run = db.get(WorkflowRun, value)
                if run and not allowed_pack(ctx.principal, run.preset.split("/", 1)[0]):
                    deny("run outside pack scope")
            if key in ("ev_id", "evidence_id") and isinstance(value, str):
                evidence(ctx, value, db=db)


def evidence(ctx, eid: str, *, db=None) -> None:
    from services.workflow.clock import Clock

    own = db is None
    db = db or SessionLocal()
    try:
        row = db.get(Evidence, eid)
        if row is None:
            raise ToolError("unknown evidence", code="not_found", retry="never")
        from fastapi import HTTPException

        from services.evidence.access import require_private_access
        try:
            require_private_access(db, row)
        except HTTPException as exc:
            if exc.status_code not in (403, 404, 422):
                raise
            raise ToolError("evidence is unavailable under current source access", code="not_found", retry="never") from exc
        pack = (row.meta or {}).get("pack", "frontier")
        if not allowed_pack(ctx.principal, pack) or not Clock.replay(ctx.as_of).visible(row):
            raise ToolError("evidence outside pack or clock scope", code="denied", retry="never")
    finally:
        if own:
            db.close()
