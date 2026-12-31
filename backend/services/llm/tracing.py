"""MLflow trace spans for LLM calls, when MLflow is installed and MLFLOW_TRACKING_URI is set.

The ``llm_calls`` row is always written; the span is an extra view for the Runs page.
"""

from __future__ import annotations

import contextlib
import os
import uuid
from collections.abc import Iterator
from typing import Any


def _mlflow():
    if not os.getenv("MLFLOW_TRACKING_URI"):
        return None
    try:
        import mlflow  # type: ignore

        return mlflow
    except Exception:
        return None


@contextlib.contextmanager
def span(name: str, attributes: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yields a dict; callers add outputs to it. ``trace_id`` is always set."""
    out: dict[str, Any] = {"trace_id": uuid.uuid4().hex}
    mlflow = _mlflow()
    if mlflow is None:
        yield out
        return
    try:
        with mlflow.start_span(name=name, span_type="LLM") as s:  # type: ignore[attr-defined]
            s.set_attributes({k: v for k, v in attributes.items() if isinstance(v, (str, int, float, bool))})
            out["trace_id"] = getattr(s, "request_id", None) or out["trace_id"]
            yield out
            s.set_outputs({k: v for k, v in out.items() if k != "trace_id"})
    except Exception:  # tracing must never break a call
        yield out
