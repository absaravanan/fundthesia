"""Generate a reviewable inventory from actual operation definitions, with no database/network access."""
from __future__ import annotations

import inspect
import json
from pathlib import Path

from db.types import sha256


def inventory() -> dict:
    from services.agents_v2.tools.base import load_all

    tools = load_all()
    result = []
    root = Path(__file__).resolve().parents[2]
    for name, spec in sorted(tools.items()):
        path = Path(inspect.getsourcefile(spec.handler))
        result.append({"name": name, "handler": f"{spec.handler.__module__}:{spec.handler.__name__}",
                       "path": str(path.relative_to(root)), "source_digest": sha256(path.read_text()),
                       "read_only": spec.read_only, "trust_tiers": sorted(spec.trust_tiers),
                       "approval": spec.hitl if spec.hitl is not None else not spec.read_only,
                       "surfaces": ["tool", "api"] + (["mcp"] if (spec.mcp if spec.mcp is not None else spec.read_only) else []),
                       "evidence": spec.evidence, "async": spec.async_})
    return {"tool_count": len(result), "tools": result,
            "status": "implementation inventory; test results and deployment are separate evidence"}


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2, sort_keys=True))
