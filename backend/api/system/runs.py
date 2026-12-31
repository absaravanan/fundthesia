"""Run viewer: runs, steps, graph (Mermaid by status), live SSE progress, cancel / resume / approve."""

from __future__ import annotations

import asyncio
import json
import os

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sse_starlette.sse import EventSourceResponse

from api.common import operator
from db.base import SessionLocal
from db.chat_models import ChatMessage, ChatTurn, Conversation
from db.llm_models import LLMCall
from db.workflow_models import StepRun, WorkflowRun
from services.auth import Principal, current_principal

router = APIRouter(prefix="/system/runs", tags=["system"])


def _run(r: WorkflowRun) -> dict:
    return {"id": r.id, "preset": r.preset, "status": r.status, "trigger": r.trigger, "cost_usd": r.cost_usd,
            "fingerprint": r.fingerprint, "started_at": str(r.started_at), "ended_at": str(r.ended_at), "error": r.error,
            "clock": r.clock, "as_of": (r.clock or {}).get("as_of"), "finished_at": str(r.ended_at) if r.ended_at else None}


def _steps(rows: list[StepRun]) -> list[dict]:
    grouped: dict[tuple, list[StepRun]] = {}
    for row in rows:
        grouped.setdefault((row.step, row.fan_index), []).append(row)
    result = []
    for attempts in grouped.values():
        s = attempts[-1]
        detail = dict(s.detail or {})
        trace = detail.pop("trace", {})
        if len(attempts) > 1:
            detail["previous_attempts"] = [{"status": old.status, "error": old.error,
                                            "started_at": str(old.started_at), "ended_at": str(old.ended_at),
                                            "trace_id": old.trace_id} for old in attempts[:-1]]
        result.append({"step": s.step, "fan_index": s.fan_index, "status": s.status, "kind": s.kind,
                       "in": s.items_in, "out": s.items_out, "abstained": s.abstained, "dropped": s.dropped,
                       "cost_usd": s.cost_usd, "error": s.error, "detail": detail, "trace_id": s.trace_id,
                       "trace_coverage": "snapshot" if trace.get("version") == 1 else "legacy",
                       "started_at": str(s.started_at) if s.started_at else None, "ended_at": str(s.ended_at) if s.ended_at else None})
    return result


def agent_run(db, run_id, p):
    query = select(ChatMessage, Conversation).join(Conversation, ChatMessage.conversation_id == Conversation.id).where(
        ChatMessage.result["run_id"].astext == run_id)
    query = query.where(Conversation.user_id == p.user_id, Conversation.workspace_id == p.workspace_id)
    row = db.execute(query.order_by(ChatMessage.created_at.desc()).limit(1)).first()
    if not row:
        return None
    message, chat = row
    result = message.result or {}
    turn = db.get(ChatTurn, result.get("turn_id")) if result.get("turn_id") else None
    cost = db.scalar(select(func.coalesce(func.sum(LLMCall.cost_usd), 0)).where(LLMCall.run_id == run_id))
    return {"id": run_id, "kind": "agent", "preset": chat.agent_id,
            "status": "paused" if result.get("interrupt") else "abstained" if result.get("abstained") else "completed",
            "cost_usd": float(cost), "conversation_id": chat.id, "as_of": str(chat.as_of) if chat.as_of else None,
            "started_at": str(turn.created_at) if turn else None, "finished_at": str(message.created_at),
            "answer": message.content, "error": result.get("stopped"),
            "steps": [{"step": s.get("tool", "tool"), "kind": "tool", "status": s.get("status", "completed"),
                       "error": s.get("error")} for s in result.get("steps", [])]}


@router.get("")
def list_runs(limit: int = Query(default=50, ge=1, le=200), preset: str | None = None,
              offset: int = Query(default=0, ge=0, le=9223372036854775807), exact: bool = False,
              p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        q = select(WorkflowRun).order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc()).offset(offset).limit(limit)
        if preset:
            q = q.where(WorkflowRun.preset == preset if exact else WorkflowRun.preset.like(f"%{preset}%"))
        return [_run(r) for r in db.execute(q).scalars()]


@router.get("/presets")
def run_presets(p: Principal = Depends(current_principal)) -> list[str]:
    """Preset choices from all visible history, including runs beyond page one."""
    with SessionLocal() as db:
        return list(db.scalars(select(WorkflowRun.preset).distinct().order_by(WorkflowRun.preset)))


@router.get("/launch-options")
def launch_options(p: Principal = Depends(current_principal)):
    from db.config_models import ConfigObject
    with SessionLocal() as db:
        return [{"pack": row.pack, "key": row.key, "name": (row.body or {}).get("name") or row.key} for row in db.scalars(select(ConfigObject).where(ConfigObject.kind == "preset", ConfigObject.status == "active").order_by(ConfigObject.pack, ConfigObject.key))]


@router.get("/{run_id}")
async def get_run(run_id: str, p: Principal = Depends(current_principal)) -> dict:
    from services.agents_v2.tools.base import ToolContext
    from services.agents_v2.tools.platform import RunIdReq, workflow_graph
    from services.workflow.clock import Clock

    with SessionLocal() as db:
        r = db.get(WorkflowRun, run_id)
        if r is None:
            trace = agent_run(db, run_id, p)
            if trace is not None:
                return trace
            raise HTTPException(404)
        steps = db.execute(select(StepRun).where(StepRun.run_id == run_id).order_by(StepRun.started_at, StepRun.id)).scalars().all()
        from services.workflow.trace import flow_definition
        flow = flow_definition(db, r)
    try:
        graph = workflow_graph(ToolContext(clock=Clock.live(), principal=p), RunIdReq(run_id=run_id)).data["mermaid"]
    except (KeyError, ValueError):
        graph = ""  # Legacy definitions may no longer exist; retain the recorded trace.
    return {**_run(r), "pins": r.pins, "graph": graph,
            "steps": _steps(steps), "flow": flow}


UNIT_STATUSES = ("done", "dropped", "abstained", "failed", "pending", "running")


def _clip(value, limit: int = 600):
    """Keep drill-down payloads small: long strings are cut, nested values pass through."""
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "…"
    return value


def _unit_subjects(db, kind: str, ids: list[str]) -> dict[str, dict]:
    """Title, link and source for the units of one kind (items, stories, insights)."""
    from db.insight_models import Insight, Story, StoryItem
    from db.platform_models import SourceItem

    if not ids:
        return {}
    if kind == "item":
        return {i.item_id: {"title": i.title, "url": i.url or i.canonical_url, "source": i.connector_type,
                            "kind": i.kind, "published_at": str(i.published_at) if i.published_at else None}
                for i in db.scalars(select(SourceItem).where(SourceItem.item_id.in_(ids)))}
    if kind == "story":
        sizes = dict(db.execute(select(StoryItem.story_id, func.count()).where(StoryItem.story_id.in_(ids))
                                .group_by(StoryItem.story_id)).all())
        return {s.id: {"title": s.title, "url": s.canonical_url, "source": f"{sizes.get(s.id, 0)} item(s)",
                       "kind": "story", "story_status": s.status,
                       "triage": {k: (s.triage or {}).get(k) for k in ("label", "probs")} if s.triage else None}
                for s in db.scalars(select(Story).where(Story.id.in_(ids)))}
    if kind == "insight":
        return {i.id: {"title": i.claim, "url": f"/intel/insight/{i.id}", "source": i.type, "kind": "insight",
                       "tier": i.tier, "insight_status": i.status}
                for i in db.scalars(select(Insight).where(Insight.id.in_(ids)))}
    return {}


def _llm_outputs(db, run_id: str, step: str, ids: list[str]) -> dict[str, dict]:
    """Latest model call per unit for this step, with the parsed cached response when one exists."""
    from db.llm_models import LLMCache

    if not ids:
        return {}
    calls = db.scalars(select(LLMCall).where(LLMCall.run_id == run_id, LLMCall.step == step,
                                             LLMCall.unit_id.in_(ids)).order_by(LLMCall.ts)).all()
    latest = {c.unit_id: c for c in calls}
    keys = [c.cache_key for c in latest.values() if c.cache_key]
    cached = {c.key: c.response for c in db.scalars(select(LLMCache).where(LLMCache.key.in_(keys)))} if keys else {}
    out = {}
    for unit_id, c in latest.items():
        response = cached.get(c.cache_key) or {}
        parsed = response.get("parsed")
        out[unit_id] = {"model": c.model, "prompt": c.prompt_ref, "outcome": c.outcome, "cache_hit": c.cache_hit,
                        "cost_usd": c.cost_usd, "error": _clip(c.error, 300),
                        "output": parsed if parsed is not None else _clip(response.get("content"))}
    return out


@router.get("/{run_id}/steps/{step}/units")
def step_units(run_id: str, step: str, status: str | None = None,
               limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0, le=100000),
               p: Principal = Depends(current_principal)) -> dict:
    """What went into and came out of one step: each unit with its status, drop reason and model output."""
    from db.workflow_models import ItemStage

    if status is not None and status not in UNIT_STATUSES:
        raise HTTPException(422, f"status must be one of {', '.join(UNIT_STATUSES)}")
    with SessionLocal() as db:
        if db.get(WorkflowRun, run_id) is None:
            raise HTTPException(404, "Run not found")
        base = select(ItemStage).where(ItemStage.run_id == run_id, ItemStage.step == step)
        counts = dict(db.execute(select(ItemStage.status, func.count()).where(ItemStage.run_id == run_id,
                                                                              ItemStage.step == step)
                                 .group_by(ItemStage.status)).all())
        q = base.where(ItemStage.status == status) if status else base
        rows = db.scalars(q.order_by(ItemStage.status, ItemStage.updated_at.desc(), ItemStage.unit_id)
                          .offset(offset).limit(limit)).all()
        by_kind: dict[str, list[str]] = {}
        for r in rows:
            by_kind.setdefault(r.unit_kind, []).append(r.unit_id)
        subjects = {k: _unit_subjects(db, k, ids) for k, ids in by_kind.items()}
        outputs = _llm_outputs(db, run_id, step, [r.unit_id for r in rows])
        units = [{"unit_kind": r.unit_kind, "unit_id": r.unit_id, "status": r.status, "drop_reason": r.drop_reason,
                  "attempts": r.attempts, "cost_usd": r.cost_usd, "output_ref": r.output_ref,
                  "updated_at": str(r.updated_at), **(subjects.get(r.unit_kind, {}).get(r.unit_id) or {}),
                  "llm": outputs.get(r.unit_id)} for r in rows]
    total = sum(counts.values()) if status is None else counts.get(status, 0)
    return {"run_id": run_id, "step": step, "counts": counts, "total": total, "offset": offset, "limit": limit,
            "units": units}


@router.get("/{run_id}/stages/{step}")
def stage_inspector(run_id: str, step: str, view: str = "input", offset: int = Query(0, ge=0),
                    limit: int = Query(25, ge=1, le=100), attempt: str | None = None,
                    p: Principal = Depends(current_principal)) -> dict:
    """Read recorded stage boundaries, preserving uncertainty for legacy traces."""
    from services.workflow.trace import decisions, flow_definition, snapshot
    if view not in ('input', 'output', 'filtered', 'records'):
        raise HTTPException(422, 'Unknown stage view')
    with SessionLocal() as db:
        run = db.get(WorkflowRun, run_id)
        if run is None:
            raise HTTPException(404, 'Run not found')
        flow = flow_definition(db, run)
        spec = next((s for s in flow['steps'] if s['id'] == step), None)
        all_rows = list(db.scalars(select(StepRun).where(StepRun.run_id == run_id, StepRun.step == step)
                                  .order_by(StepRun.started_at, StepRun.id)))
        if spec is None and not all_rows:
            raise HTTPException(404, 'Stage not found')
        latest = {r.fan_index: r for r in all_rows}
        selected = [r for idx, r in latest.items() if idx is not None] or list(latest.values())
        if attempt:
            selected = [r for r in all_rows if r.id == attempt]
            if not selected:
                raise HTTPException(404, 'Attempt not found')
        traces = [(r, (r.detail or {}).get('trace', {})) for r in selected]
        frozen = bool(traces) and all(t.get('version') == 1 for _, t in traces)
        ledger = {}
        if frozen:
            for _, t in sorted(traces, key=lambda pair: str(pair[0].ended_at or pair[0].started_at)):
                for u in t.get('decisions', []):
                    ledger[(u['unit_kind'], u['unit_id'])] = u
        else:
            ledger = {(u['unit_kind'], u['unit_id']): u for u in decisions(db, run_id, step)}
        records = []
        coverage = 'snapshot' if frozen else 'partial' if any(t.get('version') == 1 for _, t in traces) else 'unavailable'
        truncated = any(t.get('decisions_truncated', False) for _, t in traces)
        redacted = False
        total = 0
        notes = []
        if view in ('input', 'output'):
            for row, trace in traces:
                side = (trace.get('read_inputs') if view == 'input' and trace.get('read_inputs') else trace.get(view)) or {}
                if view == 'input' and trace.get('read_inputs'):
                    notes.append('Inputs were selected from the source store by this stage; the incoming workflow value was empty.')
                if not side.get('recorded'):
                    continue
                total += side.get('total', 0)
                truncated |= bool(side.get('truncated'))
                redacted |= bool(side.get('redacted'))
                for index, value in enumerate(side.get('records', [])):
                    record = {'value': value, 'fan_index': row.fan_index, 'attempt_id': row.id, 'index': index}
                    contract = side.get('contract') or ''
                    for kind in ('item', 'story', 'insight', 'entity'):
                        key = kind + '_id'
                        if isinstance(value, dict) and isinstance(value.get(key), str):
                            record.update(unit_kind=kind, unit_id=value[key]); break
                        if isinstance(value, str) and key in contract:
                            record.update(unit_kind=kind, unit_id=value); break
                    records.append(record)
            if frozen and any(not (t.get(view) or {}).get('recorded') for _, t in traces):
                coverage = 'partial'
                notes.append('Some invocations have no completed boundary snapshot yet.')
            if not records and not frozen and view == 'output' and isinstance(run.output, dict) and step in run.output:
                saved = snapshot(run.output[step])
                records = [{'value': v, 'index': i} for i, v in enumerate(saved['records'])]
                total, truncated, redacted = saved['total'], saved['truncated'], saved['redacted']
                coverage = 'retained_run_output'
            if coverage == 'unavailable':
                notes.append('This historical stage did not retain an exact ' + view + ' snapshot. Counts and record decisions are shown separately; they are not a reconstructed boundary.')
        else:
            if attempt and frozen:
                notes.append('Decisions are stage-wide observations captured when this invocation finished; other fan-out units may be included.')
            records = list(ledger.values())
            if view == 'filtered':
                records = [u for u in records if u['status'] in ('dropped', 'abstained', 'failed')]
            coverage = 'snapshot' if frozen else 'legacy_ledger' if ledger else 'unavailable'
            total = len(records)
            if not frozen:
                notes.append('Legacy work ledger: records can be superseded by later runs. This is not a complete historical input/output snapshot.')
            if not records and view == 'filtered':
                notes.append('No exclusion decisions were recorded for this stage. An input/output count difference alone does not establish filtering.')
        page = records[offset:offset + limit]
        for kind in ('item', 'story', 'insight'):
            subjects = _unit_subjects(db, kind, [r['unit_id'] for r in page if r.get('unit_kind') == kind])
            for record in page:
                if record.get('unit_kind') == kind:
                    record.update(subjects.get(record['unit_id'], {}))
        outputs = {} if attempt else _llm_outputs(db, run_id, step, [r['unit_id'] for r in page if r.get('unit_id')])
        for record in page:
            if record.get('unit_id') in outputs:
                record['llm'] = outputs[record['unit_id']]
        status_counts = {}
        for u in ledger.values():
            status_counts[u['status']] = status_counts.get(u['status'], 0) + 1
        return {'step': step, 'definition': spec, 'view': view, 'coverage': coverage,
                'total': total, 'retained': len(records), 'offset': offset, 'limit': limit,
                'records': page, 'truncated': truncated, 'redacted': redacted, 'notes': list(dict.fromkeys(notes)),
                'decision_counts': status_counts,
                'attempts': [{'id': r.id, 'fan_index': r.fan_index, 'status': r.status,
                              'started_at': str(r.started_at), 'ended_at': str(r.ended_at) if r.ended_at else None,
                              'input_count': r.items_in, 'output_count': r.items_out,
                              'detail': {k: v for k, v in (r.detail or {}).items() if k != 'trace'}} for r in all_rows]}


RAW_LIMIT = 200_000  # characters of serialised raw payload sent to the browser
TEXT_LIMIT = 50_000


@router.get("/units/{unit_kind}/{unit_id}")
def unit_detail(unit_kind: str, unit_id: str, p: Principal = Depends(current_principal)) -> dict:
    """What one unit is made of: an item's cleaned text and the raw payload its source returned, or a story's items."""
    from db.insight_models import Story, StoryItem
    from db.kg_models import Node
    from db.platform_models import RawItem, SourceItem
    from infra.connectors.runtime import hydrate_payload

    with SessionLocal() as db:
        if unit_kind == "story":
            story = db.get(Story, unit_id)
            if story is None:
                raise HTTPException(404, "Story not found")
            members = db.scalars(select(SourceItem).join(StoryItem, StoryItem.item_id == SourceItem.item_id)
                                 .where(StoryItem.story_id == unit_id).order_by(SourceItem.published_at)).all()
            return {"unit_kind": "story", "unit_id": unit_id, "title": story.title, "status": story.status,
                    "items": [{"item_id": i.item_id, "title": i.title, "url": i.url or i.canonical_url,
                               "source": i.connector_type, "published_at": str(i.published_at) if i.published_at else None}
                              for i in members]}
        if unit_kind != "item":
            raise HTTPException(422, "unit_kind must be item or story")
        item = db.get(SourceItem, unit_id)
        if item is None:
            raise HTTPException(404, "Item not found")
        ids = list(item.entities or [])
        names = {n.id: n.name for n in db.scalars(select(Node).where(Node.id.in_(ids)))} if ids else {}
        text = item.text or ""
        out = {"unit_kind": "item", "unit_id": unit_id, "title": item.title, "url": item.url,
               "canonical_url": item.canonical_url, "source": item.connector_type, "stream": item.stream,
               "kind": item.kind, "external_id": item.external_id, "authors": item.authors,
               "published_at": str(item.published_at) if item.published_at else None,
               "fetched_at": str(item.fetched_at), "available_at": str(item.available_at) if item.available_at else None,
               "entities": [{"id": i, "name": names.get(i, i)} for i in ids], "std_kind": item.std_kind, "std": item.std,
               "text": text[:TEXT_LIMIT], "text_length": len(text), "text_truncated": len(text) > TEXT_LIMIT, "raw": None}
        raw = db.get(RawItem, item.raw_id) if item.raw_id else None
        if raw is not None:
            try:
                payload, error = hydrate_payload(raw.payload, raw.blob_key), None
            except Exception as exc:  # a missing blob should not hide the rest of the item
                payload, error = raw.payload, f"blob unavailable: {exc}"
            body = json.dumps(payload, default=str, ensure_ascii=False)
            out["raw"] = {"raw_id": raw.raw_id, "stream": raw.stream, "fetched_at": str(raw.fetched_at),
                          "content_hash": raw.content_hash, "blob_key": raw.blob_key, "size": len(body),
                          "truncated": len(body) > RAW_LIMIT, "error": error,
                          "payload": payload if len(body) <= RAW_LIMIT else body[:RAW_LIMIT]}
        return out


@router.get("/{run_id}/events")
async def events(run_id: str, p: Principal = Depends(current_principal)):
    """Live progress: engine events when the run is in this process, else step_runs polling."""
    from services.workflow import engine

    with SessionLocal() as db:
        if db.get(WorkflowRun, run_id) is None:
            raise HTTPException(404, "Run not found")

    async def gen():
        seen = {}
        while True:
            e = engine.env(run_id)
            if e is not None and e.events is not None:
                try:
                    ev = await asyncio.wait_for(e.events.get(), timeout=2)
                    yield {"event": ev.get("type", "update"), "data": json.dumps(ev, default=str)}
                    if ev.get("type") == "run_end":
                        return
                    continue
                except TimeoutError:
                    pass
            with SessionLocal() as db:
                r = db.get(WorkflowRun, run_id)
                rows = db.execute(select(StepRun).where(StepRun.run_id == run_id).order_by(StepRun.started_at, StepRun.id)).scalars().all()
            current = {(s.step, s.fan_index): s for s in rows}
            for key, s in current.items():
                payload = {"step": s.step, "fan_index": s.fan_index, "status": s.status, "out": s.items_out}
                if seen.get(key) != payload:
                    yield {"event": "step", "data": json.dumps(payload)}
                    seen[key] = payload
            if r is None or r.status not in ("running", "queued"):
                yield {"event": "run_end", "data": json.dumps({"status": r.status if r else "unknown"})}
                return
            await asyncio.sleep(1.5)

    return EventSourceResponse(gen())


@router.post("/{run_id}/cancel")
def cancel(run_id: str, p: Principal = Depends(operator)) -> dict:
    from services.workflow import engine

    with SessionLocal() as db:
        if db.get(WorkflowRun, run_id) is None:
            raise HTTPException(404, "Run not found")
    return {"cancelled": engine.cancel(run_id)}


@router.post("/{run_id}/resume")
async def resume(run_id: str, p: Principal = Depends(operator)) -> dict:
    from infra.jobs.runtime import defer
    from services.workflow.tasks import resume_task

    with SessionLocal() as db:
        r = db.execute(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update()).scalar_one_or_none()
        if r is None:
            raise HTTPException(404, "Run not found")
        if r.status not in ("failed", "cancelled", "paused", "interrupted"):
            raise HTTPException(409, "Only failed, cancelled or interrupted runs can be resumed")
        previous = (r.status, r.error, r.ended_at)
        r.status, r.error, r.ended_at = "queued", None, None
        db.commit()
    try:
        job = await defer(resume_task, run_id=run_id, queue=os.getenv("INTERACTIVE_QUEUE", "pipelines"),
                          queueing_lock=f"workflow-resume:{run_id}", lock=f"workflow-resume:{run_id}")
        if job is None:
            raise RuntimeError("Resume is already queued")
    except Exception as exc:
        with SessionLocal() as db:
            r = db.execute(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update()).scalar_one_or_none()
            if r is not None and r.status == "queued":
                r.status, r.error, r.ended_at = previous
                db.commit()
        raise HTTPException(503, "Could not queue this resume. Please try again.") from exc
    return {"resumed": run_id, "status": "queued"}


@router.post("/presets/{pack}/{preset}")
async def start(pack: str, preset: str, body: dict | None = None, p: Principal = Depends(operator)) -> dict:
    from db.types import new_id
    from infra.jobs.runtime import defer
    from services.workflow.tasks import run_preset_task

    body = body or {}
    if not isinstance(body.get("params", {}), dict):
        raise HTTPException(422, "Workflow inputs must be an object")
    from db.config_models import ConfigObject
    with SessionLocal() as db:
        active = db.scalar(select(ConfigObject).where(ConfigObject.pack == pack, ConfigObject.kind == "preset", ConfigObject.key == preset, ConfigObject.status == "active"))
        if active is None:
            raise HTTPException(404, "Active workflow not found in this workspace")
    rid = new_id("run")
    await defer(run_preset_task, pack=pack, preset=preset, params=body.get("params") or {}, run_id=rid, trigger="ui",
                triggered_by=p.actor, replay_as_of=body.get("replay_as_of"), window_days=body.get("window_days"))
    return {"run_id": rid}
