"""Run fingerprint: sha256 of preset, pinned config versions, resolved models, inputs and code version (RC24).

Printed on every report and eval; an as-of replay with the same pins reproduces it.
"""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from db.types import sha256


@lru_cache(maxsize=1)
def code_version() -> str:
    if os.getenv("CODE_VERSION"):
        return os.environ["CODE_VERSION"]
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2,
                             cwd=os.path.dirname(__file__))
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        pass
    return "dev"


def fingerprint(*, preset: str, pins: dict[str, int], models: dict[str, str], inputs: dict[str, Any] | None = None,
                clock: dict[str, Any] | None = None) -> str:
    clock_part = None
    if clock and clock.get("mode") in ("replay", "historical"):
        clock_part = {"as_of": clock.get("as_of"), "window_days": clock.get("window_days")}
    return sha256({"preset": preset, "pins": dict(sorted(pins.items())), "models": dict(sorted(models.items())),
                   "inputs": inputs or {}, "clock": clock_part, "code": code_version(),
                   "lockfile": sha256((Path(__file__).resolve().parents[2] / "uv.lock").read_text()),
                   "schema": "0009_review"})
