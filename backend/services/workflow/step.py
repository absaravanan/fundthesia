"""``@step`` and the failure contract (HARNESS §3.2, ai-hedge-fund):

* ``deterministic`` failures never retry (same bytes again);
* ``critical`` steps abort the run on failure;
* ``llm`` / ``agent`` failures abstain after their retries;
* data errors (:class:`DataError`) always raise and fail the run.

A step's implementation ``kind`` is pack config (block contract, v3): the preset names a
block; the block's ``impl`` picks code, an LLM call or an agent under the same contract.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from db.base import SessionLocal
from services.llm import gateway
from services.llm.prompts import parse as parse_prompt
from services.llm.types import Abstain, LLMResult
from services.workflow import unit_ledger
from services.workflow.clock import CURRENT_CLOCK, Clock
from services.workflow.execution import RunCancelled, bind_step, require_active

KINDS = ("deterministic", "llm", "agent")


class DataError(Exception):
    """Bad or missing input data. Always raises (never retried, never abstained)."""


class CriticalStepError(RuntimeError):
    pass


@dataclass
class StepSpec:
    name: str
    fn: Callable[..., Awaitable[Any] | Any]
    kind: str = "deterministic"
    critical: bool = False
    retries: int = 0
    reads: tuple[str, ...] = ()
    writes: tuple[str, ...] = ()
    budget_usd: float | None = None
    prompt: str | None = None  # default prompt key (config kind "prompt")
    profile: str | None = None  # default model profile
    version: int = 1
    unit_kind: str | None = None
    input: str | None = None   # contract type names (block catalog, planner)
    output: str | None = None
    description: str = ""
    config_deps: tuple[str, ...] = ()  # "rules/gates", "insight_type/*" … feed the unit version
    deterministic_only: bool = False
    requires_private_run: bool = False
    cacheable: bool = True

    def contract(self) -> dict[str, Any]:
        return {"block": self.name, "kind": self.kind, "input": self.input, "output": self.output,
                "description": self.description, "critical": self.critical,
                "deterministic_only": self.deterministic_only, "requires_private_run": self.requires_private_run,
                "cacheable": self.cacheable}


STEPS: dict[str, StepSpec] = {}


def step(name: str | None = None, *, kind: str = "deterministic", critical: bool = False, retries: int = 0,
         reads: tuple[str, ...] | list[str] = (), writes: tuple[str, ...] | list[str] = (),
         budget_usd: float | None = None, prompt: str | None = None, profile: str | None = None, version: int = 1,
         unit_kind: str | None = None, input: str | None = None, output: str | None = None,
         config_deps: tuple[str, ...] | list[str] = (), deterministic_only: bool = False,
         requires_private_run: bool = False, cacheable: bool = True):
    if kind not in KINDS:
        raise ValueError(f"step kind {kind!r}")

    def deco(fn):
        n = name or f"{fn.__module__.split('.')[-1]}.{fn.__name__}"
        STEPS[n] = StepSpec(name=n, fn=fn, kind=kind, critical=critical, retries=retries, reads=tuple(reads), writes=tuple(writes), budget_usd=budget_usd, prompt=prompt,
                            profile=profile, version=version, unit_kind=unit_kind, input=input, output=output,
                            description=(fn.__doc__ or "").strip().split("\n")[0], config_deps=tuple(config_deps),
                            deterministic_only=deterministic_only, requires_private_run=requires_private_run, cacheable=cacheable)
        fn.step_name = n
        return fn

    return deco


def get_step(name: str) -> StepSpec:
    _load_step_modules()
    try:
        return STEPS[name]
    except KeyError:
        raise KeyError(f"unknown step/block implementation {name!r}")


STEP_MODULES: list[str] = [
    "services.workflow.builtin_steps",
    "services.insights.steps",
    "services.insights.product_steps",
    "services.insights.analyst",
    "packs.frontier.steps",
    "packs.funds13f.steps",
    "services.workflow.planner",  # planner preset block (planner.plan_and_run)
    "services.workspaces.monitor",
    "services.investments.workflow_steps",
]


def _load_step_modules() -> None:
    import importlib

    for m in STEP_MODULES:
        try:
            importlib.import_module(m)
        except ModuleNotFoundError as exc:
            if exc.name and m.startswith(exc.name):
                continue
            raise


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


@dataclass
class StepContext:
    run_id: str
    workflow: str
    step_id: str
    clock: Clock
    view: Any  # ConfigView
    spec: StepSpec
    params: dict[str, Any] = field(default_factory=dict)
    block: dict[str, Any] | None = None
    fan_index: int | None = None
    worker: str = "local"
    execution_owner: Any = None
    claim_tokens: dict[tuple[str, str], str] = field(default_factory=dict)
    notes: dict[str, Any] = field(default_factory=dict)  # step detail for the run viewer

    @cached_property
    def private(self) -> bool:
        from db.workflow_privacy import workflow_is_private
        with SessionLocal() as db:
            return workflow_is_private(db, self.run_id)

    @cached_property
    def namespace(self) -> str:
        pack = getattr(self.view, "pack", "frontier")
        if self.clock.is_replay:
            return f"replay:{pack}:{self.params.get('replay_namespace', self.run_id)}"
        if self.private:
            from db.types import sha256
            from infra.workspace import current_scope
            scope = current_scope()
            return f"private:{pack}:{sha256([scope.workspace_id, scope.user_id])[:20]}"
        return f"live:{pack}"

    # -- refs / db ---------------------------------------------------------
    def ref(self, **extra: Any) -> dict[str, Any]:
        return {"workflow": self.workflow, "run_id": self.run_id, "step": self.step_id, "clock": self.clock.to_dict(), "namespace": self.namespace, **extra}

    @contextmanager
    def session(self) -> Iterator[Any]:
        db = SessionLocal()
        try:
            db.info["workflow_owner"] = self.execution_owner
            require_active(db, owner=self.execution_owner)
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @property
    def impl(self) -> dict[str, Any]:
        return (self.block or {}).get("impl") or {}

    # -- config ------------------------------------------------------------
    def prompt(self, key: str | None = None):
        key = key or self.impl.get("prompt") or self.spec.prompt
        if not key:
            raise DataError(f"step {self.step_id} has no prompt configured")
        return parse_prompt(self.view.body("prompt", key))

    def unit_version(self) -> int:
        """spec.version*1000 + sum of the config versions this step depends on (monotonic on any change)."""
        total = 0
        deps = list(self.spec.config_deps)
        if self.impl.get("prompt") or self.spec.prompt:
            deps.append(f"prompt/{self.impl.get('prompt') or self.spec.prompt}")
        for dep in deps:
            kind, key = dep.split("/", 1)
            if key == "*":
                total += sum(r.version for r in self.view.list(kind))
            elif self.view.has(kind, key):
                total += self.view.get(kind, key).version
        if self.block is not None and self.view.has("block", self.block.get("block", "")):
            total += self.view.get("block", self.block["block"]).version
        return self.spec.version * 1000 + total

    # -- llm ---------------------------------------------------------------
    async def llm(self, inputs: dict[str, Any], *, schema: Any = None, prompt: str | None = None,
                  profile: str | None = None, unit: str | None = None, source: str | None = None
                  ) -> LLMResult | Abstain:
        p = self.prompt(prompt)
        context = {"pack": getattr(self.view, "pack", "frontier")}
        if self.impl.get("clock_sensitive") or any(v in p.variables() for v in ("as_of", "clock", "window")):
            context["clock"] = self.clock.to_dict()
        return await gateway.call(profile or p.role or self.spec.profile or "extract", p, inputs, schema=schema,
                                  ref=self.ref(unit=unit, source=source, cache_context=context), view=self.view,
                                  block_llm=self.impl.get("llm"), overrides=self.params.get("llm_override"),
                                  tier="reader")

    # -- unit ledger ---------------------------------------------------------
    def claim(self, unit_ids: list[str], unit_kind: str | None = None) -> list[str]:
        kind = unit_kind or self.spec.unit_kind or "item"
        v = self.unit_version()
        with self.session() as db:
            from db.types import sha256
            key = sha256({"pins": self.view.pins, "spec": self.spec.version, "block": self.block,
                          "params": self.params, "clock": self.clock.to_dict() if self.clock.is_replay else None})
            ids = unit_ledger.claim(db, namespace=self.namespace, unit_kind=kind, step=self.step_id,
                                    unit_ids=unit_ids, version=v, version_key=key,
                                    run_id=self.run_id, worker=self.worker)
            for uid in ids:
                self.claim_tokens[(kind, uid)] = db.info["unit_claims"][(self.namespace, kind, uid, self.step_id)]
            return ids

    def finish(self, unit_id: str, status: str, *, cost_usd: float = 0.0, drop_reason: str | None = None,
               output_ref: str | None = None, unit_kind: str | None = None, db: Any = None) -> None:
        kind = unit_kind or self.spec.unit_kind or "item"
        token = self.claim_tokens.get((kind, unit_id))
        def complete(session):
            unit_ledger.finish(session, namespace=self.namespace, unit_kind=kind, unit_id=unit_id,
                               step=self.step_id, status=status, cost_usd=cost_usd, drop_reason=drop_reason,
                               output_ref=output_ref, attempt_token=token)
        if db is not None:
            complete(db)
        else:
            with self.session() as session:
                complete(session)


# ---------------------------------------------------------------------------
# Execution with the failure contract
# ---------------------------------------------------------------------------


async def _invoke(fn: Callable, ctx: StepContext, inp: Any) -> Any:
    from infra.workspace import CURRENT_WORKFLOW_PRIVATE, CURRENT_WORKFLOW_RUN
    token = CURRENT_CLOCK.set(ctx.clock)
    run_token = CURRENT_WORKFLOW_RUN.set(ctx.run_id)
    private_token = CURRENT_WORKFLOW_PRIVATE.set(ctx.private)
    try:
        with bind_step(ctx):
            with SessionLocal() as db:
                require_active(db, owner=ctx.execution_owner)
            if inspect.iscoroutinefunction(fn):
                return await fn(ctx, inp)
            return await asyncio.to_thread(fn, ctx, inp)
    finally:
        CURRENT_WORKFLOW_PRIVATE.reset(private_token)
        CURRENT_WORKFLOW_RUN.reset(run_token)
        CURRENT_CLOCK.reset(token)


# Repair mode (v3 blocks): called on step failure or output schema drift with (ctx, error); filled by
# services.workflow.blocks. Hooks never change the step's outcome; they propose config drafts.
FAILURE_HOOKS: list[Callable[[StepContext, str], Awaitable[Any]]] = []


def schema_drift(ctx: StepContext, out: Any) -> str | None:
    """A block may declare ``output_schema`` (JSON Schema); output that no longer matches is schema drift."""
    schema = (ctx.block or {}).get("output_schema")
    if not schema or out is None or isinstance(out, Abstain):
        return None
    import jsonschema

    rows = out if isinstance(out, list) and (schema.get("type") != "array") else [out]
    for r in rows:
        err = next(iter(jsonschema.Draft202012Validator(schema).iter_errors(r)), None)
        if err is not None:
            return f"schema drift: {'/'.join(str(p) for p in err.path) or '<root>'}: {err.message}"[:500]
    return None


async def _fire_failure_hooks(ctx: StepContext, error: str) -> None:
    for hook in FAILURE_HOOKS:
        try:
            res = await hook(ctx, error)
            if res:
                ctx.notes.setdefault("repair", []).append(res)
        except Exception as exc:  # noqa: BLE001 - a repair attempt never fails the run
            ctx.notes.setdefault("repair", []).append({"error": f"{type(exc).__name__}: {exc}"[:300]})


async def run_step(spec: StepSpec, ctx: StepContext, inp: Any, *, kind: str | None = None,
                   critical: bool | None = None, fn: Callable | None = None) -> tuple[Any, int, str | None]:
    """Returns (output | Abstain, attempts, error)."""
    kind = kind or spec.kind
    if spec.deterministic_only and (kind != "deterministic" or fn not in (None, spec.fn)):
        raise DataError(f"step {spec.name} requires its registered deterministic implementation")
    if spec.requires_private_run and not ctx.private:
        raise DataError(f"step {spec.name} requires an owner-private workflow")
    critical = spec.critical if critical is None or spec.deterministic_only else critical
    attempts = 1 + max(spec.retries, 0)
    last: BaseException | None = None
    for a in range(attempts):
        try:
            out = await _invoke(fn or spec.fn, ctx, inp)
        except DataError:
            raise
        except (RunCancelled, CriticalStepError, asyncio.CancelledError):
            raise
        except Exception as exc:  # noqa: BLE001 - the contract decides
            last = exc
            import random

            import httpx
            from sqlalchemy.exc import OperationalError

            from infra.connectors.base import ConnectorError, ErrorClass

            transient = isinstance(exc, (httpx.TransportError, OperationalError, TimeoutError)) or (
                isinstance(exc, ConnectorError) and exc.error_class in (ErrorClass.RETRYABLE, ErrorClass.RATE_LIMITED))
            if not transient or a + 1 >= attempts:
                attempts = a + 1
                break
            await asyncio.sleep(min(2 ** a + random.random(), 30))
            continue
        drift = schema_drift(ctx, out)
        if drift is None:
            return out, a + 1, None
        await _fire_failure_hooks(ctx, drift)
        if critical:
            raise CriticalStepError(f"critical step {ctx.step_id}: {drift}")
        return Abstain("schema_drift", drift), a + 1, drift
    msg = f"{type(last).__name__}: {last}"
    await _fire_failure_hooks(ctx, msg)
    if critical:
        raise CriticalStepError(f"critical step {ctx.step_id} failed: {msg}") from last
    return Abstain("step_error", msg[:500]), attempts, msg
