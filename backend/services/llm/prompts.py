"""Prompt registry: prompts are ``prompt`` config objects (markdown + front-matter).

Body layout::

    ---
    id: triage
    version: 3
    schema: TriageBatch
    eval_suite: triage_gold
    ---
    # system
    You are ...
    # user
    Items:
    {{items}}

``{{var}}`` placeholders are filled from inputs (non-strings are JSON-dumped).
Prompts must be **date-free** so the cache hits on identical evidence: templates may
not reference run-specific variables (as_of, today, now, run_id, date).
An explicit temporal_context frontmatter flag permits as_of for time-dependent
research decisions; their cache identity includes that supplied cutoff.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

FORBIDDEN_VARS = {"as_of", "today", "now", "run_id", "date", "timestamp"}
_VAR = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.]*)\s*\}\}")
_SECTION = re.compile(r"^#\s*(system|user)\s*$", re.MULTILINE | re.IGNORECASE)


class PromptError(ValueError):
    pass


@dataclass(frozen=True)
class Prompt:
    id: str
    version: int
    system: str
    user: str
    schema: str | None = None
    role: str | None = None

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"

    def variables(self) -> set[str]:
        return set(_VAR.findall(self.system)) | set(_VAR.findall(self.user))


def parse(body: dict[str, Any]) -> Prompt:
    front, text = body.get("front", {}), body.get("text", "")
    parts = _SECTION.split(text)
    sections: dict[str, str] = {}
    if len(parts) == 1:
        sections["user"] = text.strip()
    else:
        for i in range(1, len(parts), 2):
            sections[parts[i].lower()] = parts[i + 1].strip()
    p = Prompt(id=str(front["id"]), version=int(front["version"]), system=sections.get("system", ""),
               user=sections.get("user", ""), schema=front.get("schema"), role=front.get("role"))
    bad = {v.split(".")[0] for v in p.variables()} & FORBIDDEN_VARS
    if front.get("temporal_context") is True:
        bad.discard("as_of")
    if bad:
        raise PromptError(f"prompt {p.ref} references run-specific variables {sorted(bad)}; prompts must be date-free")
    return p


def _fmt(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, indent=1)


def _lookup(inputs: dict[str, Any], dotted: str) -> Any:
    cur: Any = inputs
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise PromptError(f"missing prompt input {dotted!r}")
    return cur


def render(prompt: Prompt, inputs: dict[str, Any]) -> list[dict[str, str]]:
    def sub(text: str) -> str:
        return _VAR.sub(lambda m: _fmt(_lookup(inputs, m.group(1))), text)

    messages = []
    if prompt.system:
        messages.append({"role": "system", "content": sub(prompt.system)})
    messages.append({"role": "user", "content": sub(prompt.user)})
    return messages


def inline(id: str, system: str, user: str, version: int = 1, schema: str | None = None) -> Prompt:
    """Code-defined prompt (tests, platform helpers). Still date-free checked."""
    return parse({"front": {"id": id, "version": version, "schema": schema},
                  "text": f"# system\n{system}\n# user\n{user}"})
