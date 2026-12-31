"""Anthropic Message Batches path for backfill triage/extract (50% cheaper, slower).

    batch = BatchBuilder(settings)
    for item in items: batch.add(custom_id=item.id, messages=..., prompt_ref=...)
    bid = await batch.submit()        # llm_batches row + provider batch
    results = await collect(bid)      # {custom_id: LLMResult | Abstain} once ended

Results are written to the response cache under the same key the live path uses,
so a later live or replay call for the same input hits the cache at $0.
"""

from __future__ import annotations

import codecs
import copy
import os
from dataclasses import dataclass, field
from typing import Any

import httpx

from db.base import SessionLocal
from db.llm_models import LLMBatch, LLMCall
from db.types import new_id, now, sha256
from services.llm import batch_protocol as protocol
from services.llm import cache as cache_mod
from services.llm import prices
from services.llm.result_identity import parsed_digest, response_digest
from services.llm.roles import ModelSettings
from services.llm.types import Abstain, LLMResult, Usage
from services.workflow.execution import RunCancelled, current_owner, origin, require_active, require_origin

API = "https://api.anthropic.com/v1/messages/batches"


def _anthropic_model(model: str) -> str:
    return model.split("/", 1)[1] if model.startswith("anthropic/") else model


def _split_system(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    rest = [m for m in messages if m["role"] != "system"]
    return system, rest


@dataclass
class BatchBuilder:
    settings: ModelSettings
    requests: list[dict[str, Any]] = field(default_factory=list)

    ref: dict[str, Any] = field(default_factory=dict)

    def add(self, *, custom_id: str, messages: list[dict[str, Any]], prompt_ref: str,
            schema_name: str | None = None, schema: dict | None = None) -> None:
        if (not isinstance(custom_id, str) or not 0 < len(custom_id) <= 200
                or any(q["custom_id"] == custom_id for q in self.requests) or len(self.requests) >= protocol.MAX_REQUESTS):
            raise protocol.BatchProtocolError("invalid, duplicate or excessive batch request identity")
        key = cache_mod.cache_key(self.settings, prompt_ref, messages, schema_name)
        system, rest = _split_system(messages)
        params: dict[str, Any] = {"model": _anthropic_model(self.settings.model), "max_tokens":
                                  self.settings.max_output_tokens, "messages": rest,
                                  "temperature": self.settings.temperature}
        if system:
            params["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        self.requests.append({"custom_id": custom_id, "params": params, "cache_key": key, "prompt_ref": prompt_ref,
                              "profile": self.settings.profile, "settings": self.settings.as_dict(),
                              "ref": self.ref, "schema": schema})

    async def submit(self, transport: httpx.AsyncBaseTransport | None = None) -> str:
        protocol.requests_by_id(self.requests)
        self.requests = copy.deepcopy(self.requests)
        bid = new_id("batch")
        db = SessionLocal()
        try:
            from infra.jobs.execution import capture_execution
            envelope = capture_execution()
            self.requests = [{**q, "_workspace_execution": envelope, "_native_origin": origin(current_owner())} for q in self.requests]
            row = LLMBatch(id=bid, status="building", requests=copy.deepcopy(self.requests))
            db.add(row)
            db.commit()
            api_key = os.getenv("ANTHROPIC_API_KEY", "")
            if not api_key:
                row.status = "failed"
                row.results = {"error": "ANTHROPIC_API_KEY not configured"}
                db.commit()
                return bid
            from services.llm import budget as budget_mod
            from services.llm import gateway

            if gateway.mode() == "cache_only":
                row.status, row.results = "failed", {"error": "cache_only forbids batch submission"}
                db.commit()
                return bid
            rate = os.getenv("USD_TO_EUR")
            if rate is None or not prices.known(self.settings.model):
                row.status, row.results = "failed", {"error": "verified model price and USD_TO_EUR required"}
                db.commit()
                return bid
            for request in self.requests:
                estimate = prices.estimate(self.settings.model, len(str(request["params"]).encode("utf-8")),
                                           self.settings.max_output_tokens + (self.settings.reasoning.max_tokens or 0))
                reservation = budget_mod.reserve(db, estimate_usd=estimate, ref=self.ref,
                                                  category="llm_batch", fx_usd_eur=float(rate))
                request["spend_id"] = reservation.id
                request["activity_mode"] = gateway.activity_mode(self.settings.model)
            row.requests = [dict(q) for q in self.requests]
            db.commit()  # all submitted requests carry durable liability, even if POST times out
            require_active(db)
            db.rollback()
            async with httpx.AsyncClient(timeout=60, transport=transport, follow_redirects=False) as client:
                r = await client.post(API, headers=_headers(api_key), json={
                    "requests": [{"custom_id": q["custom_id"], "params": q["params"]} for q in self.requests]})
                r.raise_for_status()
                provider_id = r.json()["id"]
                protocol.endpoint(provider_id)
                row.provider_batch_id = provider_id
                row.status = "submitted"
                db.info["gateway_financial_observation"] = True
                db.commit()
                db.info.pop("gateway_financial_observation", None)
            return bid
        finally:
            db.close()


def _headers(key: str) -> dict[str, str]:
    return {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}


async def collect(batch_id: str, transport: httpx.AsyncBaseTransport | None = None
                  ) -> dict[str, LLMResult | Abstain] | None:
    from infra.jobs.private_recovery import pending, recover
    rows = pending(LLMBatch, LLMBatch.requests[0]["_workspace_execution"],
                   statuses=("building", "submitted", "ended", "failed"), identifier=batch_id, limit=1)
    if not rows:
        return {}
    _, owner, visibility, envelope = rows[0]
    with recover(owner, visibility, envelope):
        return await _collect_current(batch_id, transport=transport)


async def collect_pending(limit: int = 50) -> dict[str, int]:
    from infra.jobs.policy import PermanentJobError
    from infra.jobs.private_recovery import pending
    stats = {"ended": 0, "pending": 0, "blocked": 0}
    rows = pending(LLMBatch, LLMBatch.requests[0]["_workspace_execution"], statuses=("submitted",), limit=limit)
    for identifier, _, _, _ in rows:
        try:
            result = await collect(identifier)
            stats["pending" if result is None else "ended"] += 1
        except (PermanentJobError, PermissionError):
            stats["blocked"] += 1
    return stats


async def _collect_current(batch_id: str, transport: httpx.AsyncBaseTransport | None = None
                          ) -> dict[str, LLMResult | Abstain] | None:
    """Returns None while the batch is still processing."""
    from sqlalchemy import select

    from services.llm import budget as budget_mod
    from services.llm import gateway

    if gateway.mode() == "cache_only":
        return {}  # no provider status/result requests in an offline replay
    db = SessionLocal()
    try:
        row = db.execute(select(LLMBatch).where(LLMBatch.id == batch_id).with_for_update()).scalar_one_or_none()
        if row is not None and row.status == "ended":
            if row.result_format != protocol.RESULT_FORMAT:
                return {q["custom_id"]: Abstain("provider_error", "legacy batch result provenance unavailable") for q in row.requests}
            try:
                for q in row.requests:
                    require_origin(db, q.get("_native_origin"))
            except RunCancelled:
                return {q["custom_id"]: Abstain("policy", "batch workflow no longer active") for q in row.requests}
            restored = {}
            for key, value in (row.results or {}).items():
                if "result" in value:
                    payload = dict(value["result"])
                    payload["usage"] = Usage(**payload.get("usage", {}))
                    restored[key] = LLMResult(**payload)
                else:
                    restored[key] = Abstain(value["reason"], value.get("detail", ""))
            return restored
        if row is None or row.status == "failed":
            return {q["custom_id"]: Abstain("provider_error", "batch failed") for q in (row.requests if row else [])}
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        by_id = protocol.requests_by_id(row.requests)
        try:
            async with httpx.AsyncClient(timeout=60, transport=transport, follow_redirects=False) as client:
                status = await client.get(protocol.endpoint(row.provider_batch_id), headers=_headers(api_key))
                status.raise_for_status()
                if status.json().get("processing_status") != "ended":
                    return None
                decoder, chunks, size = codecs.getincrementaldecoder("utf-8")("strict"), [], 0
                async with client.stream("GET", protocol.endpoint(row.provider_batch_id, results=True), headers=_headers(api_key)) as response:
                    response.raise_for_status()
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > protocol.MAX_RESULT_BYTES:
                            raise protocol.BatchProtocolError("batch response exceeds its bound")
                        chunks.append(decoder.decode(chunk))
                    chunks.append(decoder.decode(b"", final=True))
                records = protocol.parse_results("".join(chunks), by_id)
        except (protocol.BatchProtocolError, UnicodeError, httpx.HTTPError, ValueError):
            for request in by_id.values():
                if request.get("spend_id"):
                    budget_mod.settle(db, request["spend_id"], uncertain=True, receipt="batch result protocol unavailable")
            db.commit()
            return {cid: Abstain("provider_error", "complete bounded batch result authority unavailable") for cid in by_id}
        out: dict[str, LLMResult | Abstain] = {}
        for cid, result in records.items():
            q = by_id[cid]
            if result["type"] != "succeeded":
                if q.get("spend_id"):
                    budget_mod.settle(db, q["spend_id"], uncertain=True, receipt="batch non-success charge unknown")
                out[cid] = Abstain("provider_error", result["type"])
                continue
            try:
                msg, tokens, content = protocol.message(result)
                model = "anthropic/" + msg["model"]
                if not prices.known(model):
                    raise protocol.BatchProtocolError("observed model price unavailable")
            except protocol.BatchProtocolError:
                if q.get("spend_id"):
                    budget_mod.settle(db, q["spend_id"], uncertain=True, receipt="batch usage/model unknown")
                out[cid] = Abstain("provider_error", "observed batch model/usage unavailable")
                continue
            usage = Usage(input_tokens=tokens["input_tokens"] + tokens["cache_read_input_tokens"],
                          output_tokens=tokens["output_tokens"], cached_tokens=tokens["cache_read_input_tokens"])
            cost, cost_source = prices.cost(model, usage, batch=True)
            if q.get("spend_id"):
                budget_mod.settle(db, q["spend_id"], cost_usd=cost)
            failure, parsed = None, None
            try:
                if "_native_origin" not in q and (q.get("ref") or {}).get("run_id"):
                    raise RunCancelled("legacy native batch has no original attempt authority")
                require_origin(db, q.get("_native_origin"), lock=True)
                require_active(db, lock=True)
            except RunCancelled:
                failure = Abstain("policy", "batch workflow is terminal or superseded")
            if failure is not None:
                pass
            elif model != "anthropic/" + _anthropic_model(q["params"]["model"]):
                failure = Abstain("provider_error", "observed batch model differs from submitted model")
            elif msg.get("stop_reason") == "max_tokens":
                failure = Abstain("truncated", "batch result hit max_tokens")
            elif msg.get("stop_reason") not in ("end_turn", "stop_sequence") or not content.strip():
                failure = Abstain("provider_error", "batch stop reason or text unavailable")
            else:
                try:
                    parsed = gateway.validate_output(q.get("schema"), content)
                except Exception as exc:  # noqa: BLE001 - invalid output is paid but never cached as success
                    failure = Abstain("schema", str(exc)[:300])
            call_id, ref = new_id("llm"), q.get("ref") or {}
            db.add(LLMCall(id=call_id, ts=now(),
                request_digest=sha256(q["params"]), interface_digest=sha256({"schema": q.get("schema"), "tools": None}),
                response_digest=response_digest(content, []), parsed_digest=parsed_digest(parsed),
                activity_mode=q.get("activity_mode"), usage_observed=True,
                price_snapshot=prices.snapshot(model, batch=True) if cost_source == "price_table" else None,
                execution_origin=q.get("_native_origin"), role=q.get("profile", "batch"), model=model,
                family=model.split("/", 1)[0], prompt_ref=q["prompt_ref"], settings=q.get("settings") or {},
                input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, cached_tokens=usage.cached_tokens,
                cost_usd=cost, cost_source=cost_source, outcome=failure.reason if failure is not None else "ok",
                workflow=ref.get("workflow"), run_id=ref.get("run_id"), step=ref.get("step"), source=ref.get("source"),
                unit_id=cid, batch_id=batch_id, cache_key=q["cache_key"], spend_id=q.get("spend_id")))
            if failure is not None:
                out[cid] = failure
                continue
            cache_mod.put(db, q["cache_key"], role=q.get("profile", "batch"), model=model, prompt_ref=q["prompt_ref"],
                          response={"content": content, "tool_calls": []}, usage=usage.as_dict())
            out[cid] = LLMResult(content=content, parsed=parsed, usage=usage, cost_usd=cost, model=model, call_id=call_id)
        row.status, row.ended_at, row.result_format = "ended", now(), protocol.RESULT_FORMAT
        row.results = {k: ({"result": {"content": v.content, "cost_usd": v.cost_usd, "model": v.model, "call_id": v.call_id, "usage": v.usage.as_dict(), "outcome": v.outcome}}
                           if isinstance(v, LLMResult) else {"reason": v.reason, "detail": v.detail}) for k, v in out.items()}
        # Cache admissions above hold their origin row lock through this commit.
        # Failed/stale results must still retain paid usage after cancellation.
        db.info["gateway_financial_observation"] = True
        db.commit()
        return out
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Backfill path: triage / extract over many inputs at batch price
# ---------------------------------------------------------------------------


async def backfill(profile: str, prompt: Any, inputs_by_id: dict[str, dict[str, Any]], *, schema: Any = None,
                   view: Any = None, block_llm: dict | None = None, ref: dict[str, Any] | None = None,
                   transport: httpx.AsyncBaseTransport | None = None, wait: bool = True, poll_s: float = 30.0,
                   max_wait_s: float = 24 * 3600) -> dict[str, Any]:
    """Render each input exactly like ``gateway.call`` (same messages, same resolved settings, same schema
    hint), skip inputs already cached, submit the rest as one Message Batch and (``wait``) collect.

    The results land in the response cache under the live key, so the normal pipeline run that follows
    (``insights.triage`` / ``insights.extract``) hits the cache at $0. Returns
    ``{"batch_id", "submitted", "cached", "results": {id: parsed | Abstain}}``.
    """
    import asyncio

    from services.llm import budget as budget_mod
    from services.llm import gateway
    from services.llm.prompts import render

    settings = gateway.resolve_for(prompt.role or profile, view=view, block_llm={**(block_llm or {}), "batch": True})
    if not settings.model.startswith("anthropic/"):
        return {"batch_id": None, "submitted": 0, "cached": 0, "results": {},
                "error": f"model {settings.model} has no Message Batches path; use the live gateway"}
    builder = BatchBuilder(settings, ref=dict(ref or {}))
    cached = 0
    est = 0.0
    sname = gateway._schema_name(schema)
    db = SessionLocal()
    try:
        for cid, inputs in inputs_by_id.items():
            messages = render(prompt, inputs)
            if schema is not None and messages:
                messages[-1]["content"] += "\n\nReply with JSON only, matching this schema:\n" + gateway._schema_hint(schema)
            key = cache_mod.cache_key(settings, prompt.ref, messages, sname)
            hit = db.get(cache_mod.LLMCache, key)
            if hit is not None:
                gateway._log_row(db, req=gateway.CallRequest(profile=profile, prompt_ref=prompt.ref, messages=messages,
                    ref={**builder.ref, "unit": cid}), settings=settings, model=hit.model, outcome="ok",
                    cache_hit=True, key=key)
                cached += 1
                continue
            builder.add(custom_id=cid, messages=messages, prompt_ref=prompt.ref, schema_name=sname,
                        schema=(schema if isinstance(schema, dict) else schema.model_json_schema()) if schema else None)
            est += 0.5 * prices.estimate(settings.model, sum(len(str(m["content"])) for m in messages) // 4,
                                         settings.max_output_tokens)
        db.commit()  # retain observed cache reuse even when the whole batch is cached
        if builder.requests:
            decision = budget_mod.check(db, builder.ref, estimate_usd=est)
            db.commit()
            if decision.action is not None:
                return {"batch_id": None, "submitted": 0, "cached": cached, "results": {},
                        "error": f"budget {decision.budget.scope}/{decision.budget.scope_key}: {decision.action}"}
    finally:
        db.close()
    if not builder.requests:
        return {"batch_id": None, "submitted": 0, "cached": cached, "results": {}}
    if gateway.mode() == "cache_only":
        return {"batch_id": None, "submitted": 0, "cached": cached, "results": {}, "error": "cache_only miss"}
    bid = await builder.submit(transport=transport)
    out: dict[str, Any] = {"batch_id": bid, "submitted": len(builder.requests), "cached": cached, "results": {},
                           "estimate_usd": round(est, 6)}
    if not wait:
        return out
    waited = 0.0
    while True:
        res = await collect(bid, transport=transport)
        if res is not None:
            break
        if waited >= max_wait_s:
            out["error"] = "batch still processing; call collect(batch_id) later"
            return out
        await asyncio.sleep(poll_s)
        waited += poll_s
    for cid, r in res.items():
        if isinstance(r, Abstain) or schema is None:
            out["results"][cid] = r
            continue
        try:
            out["results"][cid] = gateway.validate_output(schema, r.content)
        except Exception as exc:  # noqa: BLE001 - the live path repairs; a backfill just abstains
            out["results"][cid] = Abstain("schema", str(exc)[:300])
    return out


async def triage_backfill(pack: str, story_ids: list[str], *, batch_size: int = 20,
                          transport: httpx.AsyncBaseTransport | None = None, wait: bool = True,
                          poll_s: float = 30.0) -> dict[str, Any]:
    """Pre-compute ``insights.triage`` for a backfill at batch price. Inputs are built exactly as the
    triage step builds them (same chunks of ``batch_size`` story ids, same fields), so the pipeline's
    later triage run is a cache hit."""
    from db.insight_models import Story
    from services.config.store import ConfigView
    from services.insights import stories
    from services.insights.schema import TriageBatch
    from services.llm.prompts import parse as parse_prompt

    db = SessionLocal()
    try:
        view = ConfigView(db=db, pack=pack)
        prompt = parse_prompt(view.body("prompt", "triage"))
        inputs: dict[str, dict[str, Any]] = {}
        for i in range(0, len(story_ids), batch_size):
            chunk = story_ids[i:i + batch_size]
            rows = [{"id": sid, "title": db.get(Story, sid).title[:200],
                     "text": " ".join((m.text or "")[:400] for m in stories.members(db, sid)[:3]),
                     "entities": db.get(Story, sid).entities[:5]} for sid in chunk]
            inputs[f"triage-{i // batch_size}"] = {"items": rows}
        return await backfill("triage", prompt, inputs, schema=TriageBatch, view=view,
                              ref={"workflow": f"{pack}/backfill", "step": "triage"}, transport=transport,
                              wait=wait, poll_s=poll_s)
    finally:
        db.close()
