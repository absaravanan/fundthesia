"""Registry of pipeline entrypoints that schedules can target.

Domain packages register deterministic pipelines here (no arbitrary dotted
imports from the UI)::

    from infra.scheduler.pipelines import register_pipeline, RunContext

    @register_pipeline("frontier.ingest", description="...",
                       params_schema={"type": "object", "properties": {...}})
    async def ingest(ctx: RunContext, *, lookback_days: int = 1) -> dict: ...

A pipeline returns a dict; the optional keys ``artifacts``, ``tokens_in``,
``tokens_out`` and ``cost_usd`` are copied onto the schedule run.
"""

from __future__ import annotations

import importlib
import inspect
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class RunContext:
    schedule_id: str
    run_id: str
    scheduled_for: datetime
    trigger: str
    last_success_at: datetime | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)

    def log(self, step: str, **data: Any) -> None:
        self.trace.append({"at": datetime.utcnow().isoformat(), "step": step, **data})


@dataclass
class PipelineSpec:
    name: str
    func: Callable[..., Awaitable[dict[str, Any]]]
    description: str = ""
    params_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    queue: str = "default"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "params_schema": self.params_schema,
            "queue": self.queue,
        }


_PIPELINES: dict[str, PipelineSpec] = {}

# Modules imported on first use so their pipelines register themselves.
PIPELINE_MODULES = [
    "infra.scheduler.builtin_pipelines",
    "services.workflow.pipelines",
    "services.workflow.tracked_sources",
    "packs.frontier.pipelines",
    "services.portfolio.public_disclosure_refresh",
]


def register_pipeline(
    name: str,
    *,
    description: str = "",
    params_schema: dict[str, Any] | None = None,
    queue: str = "default",
):
    def decorator(fn):
        if not inspect.iscoroutinefunction(fn):
            raise TypeError(f"Pipeline {name} must be async")
        _PIPELINES[name] = PipelineSpec(
            name=name,
            func=fn,
            description=description or (fn.__doc__ or "").strip().split("\n")[0],
            params_schema=params_schema or {"type": "object", "properties": {}},
            queue=queue,
        )
        return fn

    return decorator


def _load_modules() -> None:
    for mod in PIPELINE_MODULES:
        try:
            importlib.import_module(mod)
        except Exception:
            logger.exception("Failed to import pipeline module %s", mod)


def get_pipeline(name: str) -> PipelineSpec:
    _load_modules()
    try:
        return _PIPELINES[name]
    except KeyError as exc:
        raise KeyError(f"Unknown pipeline '{name}'") from exc


def list_pipelines() -> list[dict[str, Any]]:
    _load_modules()
    return [spec.to_dict() for _, spec in sorted(_PIPELINES.items())]
