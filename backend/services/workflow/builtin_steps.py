"""Generic step implementations every pack can use (no domain logic)."""

from __future__ import annotations

from typing import Any

from services.workflow.step import StepContext, step


@step("core.passthrough", input="Any", output="Any")
def passthrough(ctx: StepContext, inp: Any) -> Any:
    """Return the input unchanged (joins, debugging, planner glue)."""
    return inp


@step("core.flatten", input="list[list]", output="list")
def flatten(ctx: StepContext, inp: Any) -> list:
    """Flatten one level of nesting (after a fan-out whose results are lists)."""
    out: list = []
    for x in inp or []:
        out.extend(x if isinstance(x, list) else [x])
    return out
