"""The dispatcher: rules enforced by the harness, not the prompt (TOOLS §1).

* the harness owns IDs: an ``evidence=True`` result is stored as ``Evidence(kind=tool_result)`` → ``ev-<sha8>``;
* values pass by reference: ``prev:ev-xxxx.path`` arguments are resolved before the handler runs;
* the harness owns time: date arguments are clamped to ``as_of``; future-only requests → ``not_visible_as_of``;
* loop guard: ≤ 3 calls per tool per run, near-duplicate arguments warn;
* large results are offloaded to the run's file store and the model gets a pointer;
* failures are typed (``ToolError``; network / upstream errors become ``upstream_unavailable``); a missing value is
  an abstention, never 0.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from db.base import SessionLocal
from db.types import canonical_json
from infra.connectors.base import ConnectorError
from services.agents_v2.tools.base import ToolContext, ToolError, ToolResult, ToolSpec, get
from services.evidence import store as evidence
from services.workflow.clock import parse_dt

MAX_CALLS_PER_TOOL = int(os.getenv("TOOL_MAX_CALLS", "3"))
OFFLOAD_CHARS = int(os.getenv("TOOL_OFFLOAD_CHARS", "12000"))
DATE_FIELDS = ("start", "end", "since", "until", "as_of", "event_date", "date", "due_at")


def resolve_refs(value: Any, ctx: ToolContext | None = None) -> Any:
    if isinstance(value, str) and value.startswith("prev:"):
        with SessionLocal() as db:
            if ctx is not None:
                from services.agents_v2.scope import evidence as check_evidence
                check_evidence(ctx, value[5:].partition(".")[0], db=db)
            return evidence.resolve_ref(db, value)
    if isinstance(value, dict):
        return {k: resolve_refs(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_refs(v, ctx) for v in value]
    return value


def clamp_dates(spec: ToolSpec, args: dict[str, Any], ctx: ToolContext) -> tuple[dict[str, Any], list[str]]:
    notes = []
    if not spec.as_of_aware:
        return args, notes
    out = dict(args)
    for k in DATE_FIELDS:
        if k in out and out[k]:
            d = parse_dt(out[k])
            if d and d > ctx.as_of:
                if k in ("start", "since", "event_date", "date"):
                    raise ToolError(f"{k}={out[k]} is after as_of {ctx.as_of.date()}", code="not_visible_as_of",
                                    retry="change_request")
                out[k] = ctx.as_of.isoformat()
                notes.append(f"{k} clamped to as_of")
    return out, notes


def loop_guard(spec: ToolSpec, args: dict[str, Any], ctx: ToolContext) -> str | None:
    key = canonical_json(args)
    prior = ctx.calls.setdefault(spec.name, [])
    cap = spec.max_calls or MAX_CALLS_PER_TOOL
    if spec.family != "core" and len(prior) >= cap:
        raise ToolError(f"{spec.name} called {len(prior)} times this run; use the evidence you have",
                        code="loop_guard", retry="never")
    warn = "near-duplicate call: same arguments as an earlier call" if key in prior else None
    prior.append(key)
    return warn


def _offload(ctx: ToolContext, spec: ToolSpec, payload: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(payload, default=str)
    if len(text) <= OFFLOAD_CHARS:
        return payload
    from services.background.runner import data_root

    d = Path(data_root()) / "runs" / (ctx.run_id or "adhoc") / "outputs"
    d.mkdir(parents=True, exist_ok=True)
    name = f"{spec.name}-{abs(hash(text)) % 10**10}.json"
    (d / name).write_text(text)
    preview = text[:1500]
    return {"offloaded": f"/data/runs/{ctx.run_id or 'adhoc'}/outputs/{name}", "chars": len(text), "preview": preview,
            **{k: payload[k] for k in ("ev_id", "provenance", "trust") if k in payload}}


async def dispatch(name: str, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Run one tool call after the policy layer allowed it. Returns a JSON-able dict for the model."""
    spec = get(name)
    if spec.tier == "deferred" and spec.family != "core" and ctx.surface == "tool" and name not in ctx.loaded:
        raise ToolError(f"{name} is deferred: call load_tool first", code="not_loaded", retry="change_request")
    raw = resolve_refs(args or {}, ctx)
    raw, notes = clamp_dates(spec, raw, ctx)
    warn = loop_guard(spec, raw, ctx) if ctx.surface == "tool" else None
    try:
        req = spec.request.model_validate(raw)
    except ValidationError as exc:
        raise ToolError(f"invalid arguments: {exc.errors()[:3]}", code="invalid_args", retry="change_request")
    try:
        res = await spec.handler(ctx, req) if spec.is_async_handler else await asyncio.to_thread(spec.handler, ctx, req)
    except (OSError, httpx.HTTPError, ConnectorError) as exc:  # network / upstream failures are typed
        raise ToolError(f"upstream unavailable: {type(exc).__name__}: {exc}"[:300], code="upstream_unavailable",
                        retry="later")
    if not isinstance(res, ToolResult):
        res = ToolResult(data=res, provenance=ctx.prov(spec.provider))
    out: dict[str, Any] = {"trust": "untrusted_data", "data": res.data, "provenance": res.provenance.model_dump()}
    if spec.evidence and res.data is not None:
        with SessionLocal() as db:
            ev = evidence.put(db, kind="tool_result", value={"tool": name, "args": raw, "output": res.data,
                                                            "provenance": res.provenance.model_dump()},
                              producer=f"tool:{name}", inputs=res.inputs, source_item_id=res.source_item_id,
                              available_at=parse_dt(res.provenance.available_at) or ctx.as_of, run_id=ctx.run_id,
                              meta={"pack": ctx.pack, "principal": ctx.principal.user_id, "trust": "untrusted_data"},
                              visibility="private" if spec.private_evidence_output else None)
            db.commit()
            out["ev_id"] = ev.id
    if notes or warn:
        out["notes"] = [*notes, *([warn] if warn else [])]
    if spec.private_evidence_output and len(json.dumps(out, default=str)) > OFFLOAD_CHARS:
        # The complete checked result remains owner-private evidence. Do not
        # create an unscoped adhoc file or return a misleading partial JSON body.
        return {**{key: out[key] for key in ('ev_id', 'provenance', 'trust', 'notes') if key in out},
            'data': {'retained_complete_result': True, 'read_tool': 'read_investment_result',
                'json_pointer': '/output', 'summary': res.summary}}
    return _offload(ctx, spec, out) if spec.offload_large_results else out


def iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None
