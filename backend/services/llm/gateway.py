"""The LLM gateway: the one choke point for every LLM call, from steps and agents alike.

    result = await gateway.call("triage", prompt, inputs, schema=TriageBatch,
                                ref={"workflow": "frontier.events", "run_id": ..., "step": "triage"},
                                view=config_view, block_llm=block["impl"].get("llm"))

Order of operations: resolve settings (clipped by policy) → render prompt → budget check
(skip_llm / hold / degrade) → cache lookup (key includes resolved settings) → provider call
with fallback models → truncation check → schema validation, one repair, else ``Abstain`` →
cache put (parsed successes only) → ``llm_calls`` row + trace span.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

import settings as app_settings
from db.base import SessionLocal
from db.llm_models import HeldCall, LLMCall
from db.types import new_id, now, sha256
from services.llm import budget as budget_mod
from services.llm import cache as cache_mod
from services.llm import prices, tracing
from services.llm.prompts import Prompt, render
from services.llm.providers import (
    FakeProvider,
    OpenRouterProvider,
    ProviderAccountBlocked,
    ProviderError,
    ProviderInFlightBudgetExhausted,
    ProviderRequest,
    ProviderResponse,
)
from services.llm.roles import ModelSettings, PolicyError, max_cost_per_call, model_family, resolve
from services.llm.types import Abstain, LLMResult, Usage

# ---------------------------------------------------------------------------
# Provider registry (tests swap in a FakeProvider)
# ---------------------------------------------------------------------------

_providers: dict[str, Any] = {}


def set_provider(name: str, provider: Any) -> None:
    _providers[name] = provider


def reset_providers() -> None:
    _providers.clear()


def provider_for(model: str, settings: ModelSettings) -> Any:
    if model.split("/", 1)[0].startswith("fake"):
        return _providers.setdefault("fake", FakeProvider())
    name = settings.provider or "openrouter"
    if name not in _providers:
        if name == "openrouter":
            _providers[name] = OpenRouterProvider(app_settings.OPENROUTER_API_KEY, app_settings.OPENROUTER_BASE_URL)
        else:
            raise ProviderError(f"unknown provider {name}")
    return _providers[name]


def mode() -> str:
    """live | cache_only. Read at call time so tests and the demo can flip it."""
    import os

    selected = os.getenv("LLM_MODE", app_settings.LLM_MODE)
    allowed = os.getenv('LLM_LIVE_WORKSPACES')
    if selected == 'live' and allowed is not None:
        from infra.workspace import current_scope
        if current_scope().workspace_id not in {item.strip() for item in allowed.split(',') if item.strip()}:
            return 'cache_only'
    return selected


# ---------------------------------------------------------------------------
# Settings resolution against config
# ---------------------------------------------------------------------------


def resolve_for(profile: str, *, view: Any = None, block_llm: dict | None = None, run_override: dict | None = None,
                tier: str = "reader") -> ModelSettings:
    profile_name = (block_llm or {}).get("profile") or profile
    profile_body = None
    pack_override = None
    if view is not None:
        try:
            profile_body = view.body("model_profile", profile_name)
        except KeyError:
            profile_body = None
        try:
            pack_body = view.body("pack", view.pack)
            pack_override = (pack_body.get("model_overrides") or {}).get(profile_name)
        except KeyError:
            pack_override = None
    else:
        from services.config.store import GLOBAL_PACK, ConfigNotFound, get_active

        with SessionLocal() as db:
            try:
                profile_body = dict(get_active(db, GLOBAL_PACK, "model_profile", profile_name).body)
            except ConfigNotFound:
                profile_body = None
    bl = dict(block_llm or {})
    bl.pop("profile", None)
    return resolve(profile_name, profile_body=profile_body, pack_override=pack_override, block_llm=bl,
                   run_override=run_override, tier=tier)


# ---------------------------------------------------------------------------
# Structured output
# ---------------------------------------------------------------------------

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json(text: str) -> Any:
    t = _FENCE.sub("", text.strip()).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        # tolerate prose around a single JSON object
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            return json.loads(t[start:end + 1])
        raise


def validate_output(schema: type[BaseModel] | dict | None, content: str) -> Any:
    if schema is None:
        return None
    data = parse_json(content)
    if isinstance(schema, dict):
        import jsonschema

        jsonschema.validate(data, schema)
        return data
    return schema.model_validate(data)


def _schema_name(schema: Any) -> str | None:
    if schema is None:
        return None
    return "jsonschema:" + sha256(schema if isinstance(schema, dict) else schema.model_json_schema())



def _schema_hint(schema: Any) -> str:
    js = schema if isinstance(schema, dict) else schema.model_json_schema()
    return json.dumps(js, separators=(",", ":"))[:6000]


# ---------------------------------------------------------------------------
# The call
# ---------------------------------------------------------------------------


@dataclass
class CallRequest:
    profile: str
    prompt_ref: str
    messages: list[dict[str, Any]]
    schema: Any = None
    tools: list[dict[str, Any]] | None = None
    ref: dict[str, Any] = field(default_factory=dict)
    settings: ModelSettings | None = None
    replay: bool = False  # replay of a held call (budget `hold`)
    input_digest: str | None = None
    execution_owner: Any = field(default=None, init=False, repr=False)
    execution_step: Any = field(default=None, init=False, repr=False)


def _cached_response(payload):
    from types import SimpleNamespace
    return SimpleNamespace(content=payload["content"], tool_calls=payload.get("tool_calls") or [])


def _log_row(db, *, req: CallRequest, settings: ModelSettings, model: str, outcome: str, usage: Usage | None = None,
         cost: float = 0.0, cost_source: str = "none", latency_ms: int = 0, cache_hit: bool = False,
         error: str | None = None, trace_id: str | None = None, key: str | None = None, actual_response=None, parsed_result=None, actual_messages=None) -> str:
    u = usage or Usage()
    call_id = new_id("llm")
    r = req.ref
    from services.llm.result_identity import parsed_digest, response_digest
    schema = req.schema if isinstance(req.schema, dict) else req.schema.model_json_schema() if req.schema is not None else None
    interface = {"schema": schema, "tools": req.tools}
    origin = None
    if req.execution_owner is not None:
        origin = {"workspace_id": req.execution_owner.workspace_id, "run_id": req.execution_owner.run_id,
                  "attempt": req.execution_owner.attempt, "step": req.execution_step.step_id if req.execution_step else None}
    db.add(LLMCall(
        input_digest=req.input_digest, interface_digest=sha256(interface), execution_origin=origin,
        activity_mode=activity_mode(model), usage_observed=usage is not None and u.observed and not cache_hit,
        price_snapshot=prices.snapshot(model, batch=settings.batch) if cost_source == "price_table" else None,
        request_digest=sha256({"messages": actual_messages if actual_messages is not None else req.messages, "interface": interface}),
        response_digest=response_digest(actual_response.content, actual_response.tool_calls) if actual_response is not None else None,
        parsed_digest=parsed_digest(parsed_result),
        id=call_id, ts=now(), role=settings.profile, model=model, family=model_family(model), prompt_ref=req.prompt_ref,
        settings=settings.as_dict(), input_tokens=u.input_tokens, output_tokens=u.output_tokens,
        cached_tokens=u.cached_tokens, reasoning_tokens=u.reasoning_tokens, cost_usd=cost, cost_source=cost_source,
        latency_ms=latency_ms, cache_hit=cache_hit, outcome=outcome, error=error, workflow=r.get("workflow"),
        run_id=r.get("run_id"), step=r.get("step"), agent=r.get("agent"), source=r.get("source"),
        unit_id=r.get("unit"), trace_id=trace_id, cache_key=key, spend_id=r.get("_spend_id"),
    ))
    return call_id


def _log(db, **kwargs):
    if kwargs.get("actual_response") is not None and kwargs.get("usage") is not None:
        with SessionLocal() as observation_db:
            observation_db.info["gateway_financial_observation"] = True
            call_id = _log_row(observation_db, **kwargs)
            observation_db.commit()
            return call_id
    return _log_row(db, **kwargs)


async def _provider_call(req: CallRequest, settings: ModelSettings, messages: list[dict[str, Any]]
                         ) -> tuple[ProviderResponse, str]:
    last: Exception | None = None
    req.ref.pop("_spend_id", None)
    from services.workflow.execution import require_active
    for model in (settings.model, *settings.fallback_models):
        provider = provider_for(model, settings)
        if hasattr(provider, "require_available"):
            provider.require_available()
        with SessionLocal() as status_db:
            require_active(status_db, owner=req.execution_owner)
        # Cache paths never arrive here. Persist liability before any network dispatch.
        if not prices.known(model):
            raise ProviderError(f"unknown price for {model}; paid dispatch held")
        rate = os.getenv("USD_TO_EUR")
        if rate is None and not (model.split("/", 1)[0].startswith("fake") or model.startswith("local/")):
            raise ProviderError("USD_TO_EUR must be configured before paid dispatch")
        upper = prices.estimate(model, sum(len(str(m).encode("utf-8")) for m in messages)
                                + len(str(req.tools or []).encode("utf-8")),
                                settings.max_output_tokens + (settings.reasoning.max_tokens or 0))
        sb = budget_mod.current_step_budget()
        if sb is not None and not sb.allows(upper):
            raise ProviderError("block budget insufficient for provider attempt")
        if max_cost_per_call() is not None and upper > max_cost_per_call():
            raise ProviderError("provider attempt exceeds per-call budget")
        try:
            with SessionLocal() as charge_db:
                reservation = budget_mod.reserve(charge_db, estimate_usd=upper, ref=req.ref,
                                                  fx_usd_eur=float(rate or "1"))
                rid = reservation.id
                charge_db.commit()
        except budget_mod.BudgetError as exc:
            raise ProviderError(str(exc)) from exc
        req.ref["_spend_id"] = rid
        # Reserve the shared in-process block cap before yielding to another concurrent call.
        if sb is not None:
            sb.spent_usd += upper
        try:
            provider = provider_for(model, settings)
            with SessionLocal() as status_db:
                require_active(status_db, owner=req.execution_owner)
            resp = await provider.complete(ProviderRequest(settings=settings, model=model, messages=messages,
                                                           tools=req.tools, json_mode=req.schema is not None))
            actual, _ = prices.cost(model, resp.usage, batch=settings.batch)
            with SessionLocal() as charge_db:
                charge_db.info["gateway_financial_observation"] = True
                if resp.usage.observed or resp.usage.cost_usd is not None:
                    budget_mod.settle(charge_db, rid, cost_usd=actual)
                else:
                    budget_mod.settle(charge_db, rid, uncertain=True)
                charge_db.commit()
            req.ref["_spend_id"] = rid
            if sb is not None:
                sb.spent_usd += actual - upper
            return resp, model
        except BaseException as exc:
            with SessionLocal() as charge_db:
                charge_db.info["gateway_financial_observation"] = True
                if isinstance(exc, (ProviderAccountBlocked, ProviderInFlightBudgetExhausted)):
                    budget_mod.settle(charge_db, rid, cost_usd=0.0,
                                      receipt=("Definitive provider in-flight budget rejection: " if isinstance(exc, ProviderInFlightBudgetExhausted)
                                               else "Definitive provider account rejection: ") + str(exc)[:400])
                else:
                    budget_mod.settle(charge_db, rid, uncertain=True)
                charge_db.commit()
            if isinstance(exc, (ProviderAccountBlocked, ProviderInFlightBudgetExhausted)):
                if sb is not None:
                    sb.spent_usd -= upper
                raise
            if not isinstance(exc, ProviderError):
                raise
            last = exc
    raise ProviderError(str(last))


async def execute(req: CallRequest) -> LLMResult | Abstain:
    settings = req.settings
    assert settings is not None
    from services.workflow.execution import current_owner, current_step, require_active
    req.execution_owner, req.execution_step = current_owner(), current_step()
    db = SessionLocal()
    try:
        require_active(db, owner=req.execution_owner)
        # Frozen cache reads cannot consume a monetary budget and remain available after paid work stops.
        initial_key = cache_mod.cache_key(settings, req.prompt_ref, req.messages, _schema_name(req.schema),
                                          req.tools, context=req.ref.get("cache_context"))
        initial_hit = cache_mod.get(db, initial_key)
        if initial_hit is not None:
            payload = initial_hit.response
            parsed = validate_output(req.schema, payload["content"]) if req.schema is not None else None
            call_id = _log(db, req=req, settings=settings, model=initial_hit.model, outcome="ok",
                           cache_hit=True, key=initial_key,
                           actual_response=_cached_response(payload), parsed_result=parsed)
            db.commit()
            return LLMResult(content=payload["content"], parsed=parsed, tool_calls=payload.get("tool_calls") or [],
                             cache_hit=True, call_id=call_id, model=initial_hit.model, cost_usd=0.0)
        if mode() == "cache_only":
            _log(db, req=req, settings=settings, model=settings.model, outcome="cache_miss", key=initial_key)
            db.commit()
            return Abstain("cache_miss", "LLM_MODE=cache_only and no cached response")
        # 1. budget
        est = prices.estimate(settings.model, sum(len(str(m.get("content", ""))) for m in req.messages) // 4,
                              settings.max_output_tokens)
        cap = max_cost_per_call()
        if cap is not None and est > cap:
            _log(db, req=req, settings=settings, model=settings.model, outcome="skipped_budget",
                 error=f"estimated ${est:.4f} > per-call cap ${cap}")
            db.commit()
            return Abstain("budget_skip", f"estimated cost {est:.4f} over per-call cap", degraded=True)
        sb = budget_mod.current_step_budget()
        if sb is not None and not sb.allows(est):
            sb.refused += 1
            _log(db, req=req, settings=settings, model=settings.model, outcome="skipped_budget",
                 error=f"{sb.label} budget: spent ${sb.spent_usd:.4f} + est ${est:.4f} > ${sb.cap_usd}")
            db.commit()
            return Abstain("budget_skip", f"{sb.label} budget_usd {sb.cap_usd} reached", degraded=True)
        # the estimate is part of the check, so one call cannot overshoot a cap
        decision = budget_mod.check(db, req.ref, estimate_usd=est)
        if decision.action == "degrade" and decision.degrade_to and decision.degrade_to != settings.profile:
            settings = resolve_for(decision.degrade_to, tier="reader" if req.tools is None else "analyst")
            req.settings = settings
        elif decision.action == "skip_llm":
            _log(db, req=req, settings=settings, model=settings.model, outcome="skipped_budget",
                 error=f"{decision.budget.scope}/{decision.budget.scope_key} cap reached")
            db.commit()
            return Abstain("budget_skip", "budget cap reached; deterministic path", degraded=True)
        elif decision.action == "hold":
            if req.replay:  # a replayed call that is still over budget stays in the queue (no duplicate row)
                return Abstain("budget_hold", "still over budget", degraded=True)
            from infra.jobs.execution import capture_execution
            db.add(HeldCall(id=new_id("held"), request={**held_request(req), "_workspace_execution": capture_execution(),
                                                       "_original_cache_key": initial_key}))
            _log(db, req=req, settings=settings, model=settings.model, outcome="held_budget")
            db.commit()
            return Abstain("budget_hold", "budget cap reached; queued for next period", degraded=True)

        # 2. cache
        key = cache_mod.cache_key(settings, req.prompt_ref, req.messages, _schema_name(req.schema), req.tools, context=req.ref.get("cache_context"))
        hit = cache_mod.get(db, key)
        if hit is not None:
            resp = hit.response
            parsed = None
            if req.schema is not None:
                parsed = validate_output(req.schema, resp["content"])
            call_id = _log(db, req=req, settings=settings, model=hit.model, outcome="ok", cache_hit=True, key=key,
                           actual_response=_cached_response(resp), parsed_result=parsed)
            db.commit()
            return LLMResult(content=resp["content"], parsed=parsed, tool_calls=resp.get("tool_calls") or [],
                             cache_hit=True, call_id=call_id, model=hit.model, cost_usd=0.0)
        if mode() == "cache_only":
            _log(db, req=req, settings=settings, model=settings.model, outcome="cache_miss", key=key)
            db.commit()
            return Abstain("cache_miss", "LLM_MODE=cache_only and no cached response")

        # Release admission locks before any provider await so cancellation remains responsive.
        db.rollback()
        # 3. provider (+ one repair)
        messages = list(req.messages)
        total_usage = Usage()
        total_cost = 0.0
        outcome = "ok"
        with tracing.span(f"llm.{settings.profile}", {"model": settings.model, "prompt": req.prompt_ref,
                                                      **{k: str(v) for k, v in req.ref.items() if v}}) as sp:
            for attempt in range(2):
                t0 = time.monotonic()
                try:
                    resp, model = await _provider_call(req, settings, messages)
                except ProviderError as exc:
                    reason = ("provider_in_flight_budget_exhausted" if isinstance(exc, ProviderInFlightBudgetExhausted)
                              else "provider_account_blocked" if isinstance(exc, ProviderAccountBlocked) else "provider_error")
                    error = (reason + ":" if reason != "provider_error" else "") + str(exc)
                    _log(db, req=req, settings=settings, model=settings.model, outcome="error", error=error[:500],
                         trace_id=sp["trace_id"], key=key)
                    db.commit()
                    return Abstain(reason, str(exc)[:300])
                from services.workflow.execution import RunCancelled
                try:
                    require_active(db, owner=req.execution_owner)
                except RunCancelled:
                    db.rollback()
                    db.info["gateway_financial_observation"] = True
                    cost, cost_source = prices.cost(model, resp.usage, batch=settings.batch)
                    _log(db, req=req, settings=settings, model=model, outcome="stale_execution", usage=resp.usage,
                         cost=cost, cost_source=cost_source, actual_response=resp, actual_messages=messages)
                    db.commit()
                    raise
                latency = resp.latency_ms or int((time.monotonic() - t0) * 1000)
                c, csrc = prices.cost(model, resp.usage, batch=settings.batch)
                total_cost += c
                for f in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"):
                    setattr(total_usage, f, getattr(total_usage, f) + getattr(resp.usage, f))
                if resp.finish_reason == "length":
                    _log(db, req=req, settings=settings, model=model, outcome="truncated", usage=resp.usage, cost=c,
                         cost_source=csrc, latency_ms=latency, trace_id=sp["trace_id"], key=key,
                         error="finish_reason=length; tool calls discarded", actual_response=resp, actual_messages=messages)
                    db.commit()
                    return Abstain("truncated", "output hit max_output_tokens")
                if resp.finish_reason is None:
                    _log(db, req=req, settings=settings, model=model, outcome="error", usage=resp.usage, cost=c,
                         cost_source=csrc, latency_ms=latency, trace_id=sp["trace_id"], key=key,
                         error="missing finish_reason", actual_response=resp, actual_messages=messages)
                    db.commit()
                    return Abstain("provider_error", "missing finish_reason")
                try:
                    parsed = validate_output(req.schema, resp.content) if not resp.tool_calls else None
                except (ValueError, ValidationError, Exception) as exc:  # noqa: B014
                    if attempt == 0:
                        _log(db, req=req, settings=settings, model=model, outcome="repair", usage=resp.usage, cost=c,
                             cost_source=csrc, latency_ms=latency, trace_id=sp["trace_id"], key=key,
                             error=str(exc)[:500], actual_response=resp, actual_messages=messages)
                        db.rollback()
                        messages = messages + [
                            {"role": "assistant", "content": resp.content},
                            {"role": "user", "content": "Your reply did not match the required JSON schema. "
                                                        f"Error: {str(exc)[:800]}\nSchema: {_schema_hint(req.schema)}\n"
                                                        "Reply with corrected JSON only."},
                        ]
                        outcome = "repaired"
                        continue
                    _log(db, req=req, settings=settings, model=model, outcome="abstain", usage=resp.usage, cost=c,
                         cost_source=csrc, latency_ms=latency, trace_id=sp["trace_id"], key=key,
                         error=f"schema: {str(exc)[:400]}", actual_response=resp, actual_messages=messages)
                    db.commit()
                    return Abstain("schema", str(exc)[:300])
                call_id = _log(db, req=req, settings=settings, model=model, outcome=outcome, usage=resp.usage,
                               cost=c, cost_source=csrc, latency_ms=latency, trace_id=sp["trace_id"], key=key,
                               actual_response=resp, parsed_result=parsed, actual_messages=messages)
                require_active(db, owner=req.execution_owner)
                cache_mod.put(db, key, role=settings.profile, model=model, prompt_ref=req.prompt_ref,
                              response={"content": resp.content, "tool_calls": resp.tool_calls},
                              usage=total_usage.as_dict())
                db.commit()
                sp.update({"outcome": outcome, "cost_usd": total_cost})
                return LLMResult(content=resp.content, parsed=parsed, tool_calls=resp.tool_calls, usage=total_usage,
                                 cost_usd=total_cost, call_id=call_id, model=model, outcome=outcome)
        return Abstain("schema", "unreachable")  # pragma: no cover
    finally:
        db.close()


async def call(profile: str, prompt: Prompt, inputs: dict[str, Any], *, schema: Any = None,
               ref: dict[str, Any] | None = None, view: Any = None, block_llm: dict | None = None,
               overrides: dict | None = None, tier: str = "reader") -> LLMResult | Abstain:
    """Single entry used by steps (prompt-registry path)."""
    try:
        settings = resolve_for(prompt.role or profile, view=view, block_llm=block_llm, run_override=overrides,
                               tier=tier)
    except PolicyError as exc:
        return Abstain("policy", str(exc))
    messages = render(prompt, inputs)
    if schema is not None and messages:
        messages[-1]["content"] += "\n\nReply with JSON only, matching this schema:\n" + _schema_hint(schema)
    return await execute(CallRequest(profile=settings.profile, prompt_ref=prompt.ref, messages=messages,
                                     schema=schema, ref=dict(ref or {}), settings=settings, input_digest=sha256(inputs)))


async def chat(profile: str, messages: list[dict[str, Any]], *, prompt_ref: str, tools: list[dict] | None = None,
               ref: dict[str, Any] | None = None, settings: ModelSettings | None = None, schema: Any = None,
               tier: str = "analyst") -> LLMResult | Abstain:
    """Agent path: raw message list (+ tool schemas). Same budget, cache, log and truncation rules."""
    try:
        s = settings or resolve_for(profile, tier=tier)
    except PolicyError as exc:
        return Abstain("policy", str(exc))
    return await execute(CallRequest(profile=s.profile, prompt_ref=prompt_ref, messages=messages, tools=tools,
                                     schema=schema, ref=dict(ref or {}), settings=s))


# ---------------------------------------------------------------------------
# Budget `hold`: queued requests are replayed once the period resets
# ---------------------------------------------------------------------------

HELD_RESULT_HOOKS: list[Any] = []  # fn(held_row, result) — e.g. a step re-queues its unit when its call ran


def _schema_ref(schema: Any) -> dict[str, Any] | None:
    if schema is None:
        return None
    if isinstance(schema, dict):
        return {"json_schema": schema}
    return {"import": f"{schema.__module__}:{schema.__qualname__}"}


def _schema_from_ref(ref: dict[str, Any] | None) -> Any:
    if not ref:
        return None
    if "json_schema" in ref:
        return ref["json_schema"]
    import importlib

    mod, _, qual = ref["import"].partition(":")
    obj: Any = importlib.import_module(mod)
    for part in qual.split("."):
        obj = getattr(obj, part)
    return obj


def held_request(req: CallRequest) -> dict[str, Any]:
    return {"profile": req.profile, "prompt_ref": req.prompt_ref, "messages": req.messages, "ref": req.ref,
            "tools": req.tools, "schema": _schema_ref(req.schema),
            "settings": req.settings.as_dict() if req.settings else None,
            "input_digest": req.input_digest, "native_execution": req.execution_owner is not None}


def _settings_from_dict(d: dict[str, Any]) -> ModelSettings:
    from services.llm.roles import Reasoning

    d = dict(d)
    d["fallback_models"] = tuple(d.get("fallback_models") or ())
    r = d.get("reasoning") or {}
    d["reasoning"] = Reasoning(**r) if isinstance(r, dict) else r
    return ModelSettings(**d)


async def replay_held(limit: int = 50) -> dict[str, int]:
    from infra.jobs.policy import PermanentJobError
    from infra.jobs.private_recovery import pending, recover
    stats = {"done": 0, "failed": 0, "still_held": 0}
    rows = pending(HeldCall, HeldCall.request["_workspace_execution"], statuses=("held",), limit=limit)
    for identifier, owner, visibility, envelope in rows:
        try:
            with recover(owner, visibility, envelope):
                result = await _replay_held_current(identifier)
            for key, value in result.items():
                stats[key] += value
        except (PermanentJobError, PermissionError):
            # Revoked or unknown owners remain intact for review. Their private
            # request is never opened, replayed under service authority or sent.
            stats["still_held"] += 1
    return stats


async def _replay_held_current(identifier: str) -> dict[str, int]:
    """Periodic job: replay ``llm_held_calls`` (status ``held``) whose budget has room again.

    A row whose budget is still breached stays ``held``; a replayed call that succeeds is ``done`` (its
    response is in the cache, so the original step's next run hits it at $0); an abstention is ``failed``.
    """
    from sqlalchemy import select

    stats = {"done": 0, "failed": 0, "still_held": 0}
    db = SessionLocal()
    try:
        rows = db.execute(select(HeldCall).where(HeldCall.status == "held", HeldCall.id == identifier).order_by(HeldCall.created_at)
                          .limit(1).with_for_update(skip_locked=True)).scalars().all()
        ids = [r.id for r in rows]
        for r in rows:
            r.status = "replaying"
        db.commit()
    finally:
        db.close()
    for hid in ids:
        db = SessionLocal()
        try:
            row = db.get(HeldCall, hid)
            body = dict(row.request or {})
            if body.get("native_execution") or (body.get("ref") or {}).get("workflow") and (body.get("ref") or {}).get("run_id"):
                row.status, row.error, row.released_at = "failed", "native workflow requires a fresh invocation", now()
                db.commit()
                stats["failed"] += 1
                continue
            model = (body.get("settings") or {}).get("model") or ""
            est = prices.estimate(model, sum(len(str(m.get("content", ""))) for m in body.get("messages") or []) // 4,
                                  int((body.get("settings") or {}).get("max_output_tokens") or 0)) if model else 0.0
            if budget_mod.check(db, body.get("ref") or {}, estimate_usd=est).action is not None:
                db.rollback()
                row = db.get(HeldCall, hid)
                row.status = "held"
                db.commit()
                stats["still_held"] += 1
                continue
            db.rollback()
            try:
                settings = (_settings_from_dict(body["settings"]) if body.get("settings")
                            else resolve_for(body["profile"]))
                schema = _schema_from_ref(body.get("schema"))
                result = await execute(CallRequest(profile=body["profile"], prompt_ref=body["prompt_ref"],
                                                   messages=body["messages"], schema=schema, tools=body.get("tools"),
                                                   ref=dict(body.get("ref") or {}), settings=settings, replay=True, input_digest=body.get("input_digest")))
            except Exception as exc:  # noqa: BLE001 - a broken held row must not block the queue
                result = Abstain("replay_error", f"{type(exc).__name__}: {exc}"[:300])
            row = db.get(HeldCall, hid)
            row.attempts = (row.attempts or 0) + 1
            if isinstance(result, Abstain) and result.reason == "budget_hold":
                row.status = "held"
                stats["still_held"] += 1
            elif isinstance(result, Abstain):
                row.status, row.error, row.released_at = "failed", f"{result.reason}: {result.detail}"[:1000], now()
                stats["failed"] += 1
            else:
                row.status, row.released_at = "done", now()
                # Direct legacy callers may not have entered a pinned scope
                # before holding. Retain the original owner-qualified key as
                # well as the recovery key so their next retry stays free.
                if body.get("_original_cache_key"):
                    cache_mod.put(db, body["_original_cache_key"], role=body["profile"], model=result.model,
                                  prompt_ref=body["prompt_ref"], response={"content": result.content, "tool_calls": result.tool_calls},
                                  usage=result.usage.as_dict())
                row.result = {"call_id": result.call_id, "cost_usd": result.cost_usd, "cache_hit": result.cache_hit,
                              "model": result.model}
                stats["done"] += 1
            db.commit()
            for hook in HELD_RESULT_HOOKS:
                try:
                    hook(row, result)
                except Exception:  # noqa: BLE001
                    pass
        finally:
            db.close()
    return stats


def activity_mode(model: str) -> str:
    from services.workflow.clock import CURRENT_CLOCK
    clock = CURRENT_CLOCK.get()
    if clock is not None and clock.is_replay:
        return "replay"
    if model.split("/", 1)[0].startswith("fake"):
        return "demo"
    return "cache_only" if mode() == "cache_only" else "live"
