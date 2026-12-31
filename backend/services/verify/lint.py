"""Digest lint (T4 for generated products): required sections present, a falsifier for every PM idea,
≥ 1 ``ev-`` citation per bullet, and no number outside the evidence pack (number drift)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from services.verify import numbers
from services.verify.citations import EV

BULLET = re.compile(r"^\s*(?:[-*•]|\d+\.)\s+(.*)$")
HEADING = re.compile(r"^\s*#{1,4}\s+(.*)$")
NOTHING_MATERIAL = "NOTHING_MATERIAL"


@dataclass
class LintResult:
    ok: bool
    problems: list[str] = field(default_factory=list)
    sections: list[str] = field(default_factory=list)
    bullets: int = 0
    uncited: list[str] = field(default_factory=list)


def sections_of(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    cur = "_preamble"
    for line in (text or "").splitlines():
        h = HEADING.match(line)
        if h:
            cur = h.group(1).strip().lower()
            out.setdefault(cur, [])
            continue
        out.setdefault(cur, []).append(line)
    return out


def lint(text: str, *, required_sections: Iterable[str], pack_ids: Iterable[str], pack_values: Iterable[Any] = (),
         falsifier_sections: Iterable[str] = ("ideas",), strict_prose: bool = False) -> LintResult:
    if not strict_prose and (text or "").strip().startswith(NOTHING_MATERIAL):
        return LintResult(ok=True, sections=[NOTHING_MATERIAL])
    required_sections = tuple(required_sections)
    falsifier_sections = tuple(falsifier_sections)
    secs = sections_of(text)
    names = list(secs)
    problems = []
    for req in required_sections:
        if not any(req.casefold() == n.casefold() if strict_prose else req.lower() in n for n in names):
            problems.append(f"missing section: {req}")
    pack = set(pack_ids)
    uncited, n_bullets = [], 0
    for name, lines in secs.items():
        for ln in lines:
            m = BULLET.match(ln)
            if not m:
                continue
            n_bullets += 1
            ids = EV.findall(m.group(1))
            if not any(i in pack for i in ids):
                uncited.append(m.group(1)[:120])
            if any(f in name for f in falsifier_sections) and "falsif" not in m.group(1).lower():
                problems.append(f"idea without falsifier: {m.group(1)[:80]}")
    if strict_prose:
        fixed = {name.strip().casefold() for name in required_sections}
        for line in (text or "").splitlines():
            if not line.strip() or not any(character.isalnum() for character in line):
                continue
            heading = HEADING.match(line)
            if heading and heading.group(1).strip().casefold() in fixed:
                continue
            if not any(eid in pack for eid in EV.findall(line)):
                problems.append(f"prose without a citation: {line.strip()[:80]}")
    if uncited:
        problems.append(f"{len(uncited)} bullet(s) without an evidence citation")
    pv = list(pack_values)
    if pv:
        bad = [r.number.text for r in numbers.check_text(EV.sub("", text), pv) if r.verdict == "redact"]
        if bad:
            problems.append(f"numbers not in the evidence pack: {', '.join(bad[:5])}")
    return LintResult(ok=not problems, problems=problems, sections=names, bullets=n_bullets, uncited=uncited)
