"""Decision tables (gates, materiality, routing) on GoRules ZEN, with a YAML-equivalent Python fallback.

Pack rules (config kind ``rules``) use a compact table format::

    {"id": "materiality", "version": 3, "table": {
        "hit": "first",
        "inputs": ["type", "source_tier", "exposure", "novelty"],
        "outputs": ["tier", "rationale"],
        "rows": [
          {"id": "m1", "when": {"type": "\"compute_deal\",\"financing\"", "source_tier": "\"official\",\"filing\"",
                                 "exposure": "\"holding\""},
           "then": {"tier": "critical", "rationale": "Direct revenue line for a public supplier"}},
          {"id": "m9", "when": {}, "then": {"tier": "low", "rationale": "Default"}}]}}

``when`` cells are ZEN unary expressions (empty = any; ``"a","b"`` = one of; ``>= 0.4``; ``[0.2..0.6]``;
``true``). ``hit: first`` returns the first matching row, ``collect`` returns all. The trace (row ids fired)
becomes ``why_flagged``; the rules hash goes into ``score_version``.
"""

from __future__ import annotations

import json
import math
import operator
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from db.types import sha256

SEMANTICS_VERSION = "unknown-inputs-v2"


@dataclass
class RuleResult:
    outputs: list[dict[str, Any]]
    rows: list[str]
    engine: str
    inputs: dict[str, Any] = field(default_factory=dict)

    @property
    def first(self) -> dict[str, Any]:
        return self.outputs[0] if self.outputs else {}


def rules_hash(body: dict[str, Any]) -> str:
    return sha256(body)[:12]


# ---------------------------------------------------------------------------
# ZEN
# ---------------------------------------------------------------------------


def to_jdm(table: dict[str, Any]) -> dict[str, Any]:
    inputs = [{"id": f"i{k}", "name": n, "field": n} for k, n in enumerate(table["inputs"])]
    outputs = [{"id": f"o{k}", "name": n, "field": n} for k, n in enumerate(table["outputs"])]
    rules = []
    for row in table["rows"]:
        r = {"_id": row["id"]}
        for k, n in enumerate(table["inputs"]):
            r[f"i{k}"] = str(row.get("when", {}).get(n, "") or "")
        for k, n in enumerate(table["outputs"]):
            r[f"o{k}"] = json.dumps(row.get("then", {}).get(n))
        rules.append(r)
    return {
        "nodes": [
            {"id": "in", "type": "inputNode", "name": "Request", "position": {"x": 0, "y": 0}},
            {"id": "t", "type": "decisionTableNode", "name": "table", "position": {"x": 200, "y": 0},
             "content": {"hitPolicy": table.get("hit", "first"), "inputs": inputs, "outputs": outputs, "rules": rules}},
            {"id": "out", "type": "outputNode", "name": "Response", "position": {"x": 400, "y": 0}},
        ],
        "edges": [{"id": "e1", "sourceId": "in", "targetId": "t", "type": "edge"},
                  {"id": "e2", "sourceId": "t", "targetId": "out", "type": "edge"}],
    }


@lru_cache(maxsize=128)
def _zen_decision(table_json: str):
    import zen  # type: ignore

    return zen.ZenEngine().create_decision(json.dumps(to_jdm(json.loads(table_json))))


def _eval_zen(table: dict[str, Any], inputs: dict[str, Any]) -> RuleResult:
    d = _zen_decision(json.dumps(table, sort_keys=True))
    res = d.evaluate(inputs, {"trace": True})
    out = res.get("result")
    trace = (res.get("trace") or {}).get("t", {}).get("traceData")
    if table.get("hit", "first") == "collect":
        outs = out if isinstance(out, list) else ([out] if out else [])
        rows = [t["rule"]["_id"] for t in (trace or [])] if isinstance(trace, list) else []
    else:
        outs = [out] if out else []
        rows = [trace["rule"]["_id"]] if trace and trace.get("rule") else []
    return RuleResult(outputs=outs, rows=rows, engine="zen", inputs=inputs)


# ---------------------------------------------------------------------------
# Python fallback (same unary-expression subset)
# ---------------------------------------------------------------------------

_CMP = re.compile(r"^(>=|<=|>|<|==|!=)\s*(.+)$")
_RANGE = re.compile(r"^\[\s*(-?[\d.]+)\s*\.\.\s*(-?[\d.]+)\s*\]$")


def _literal(tok: str) -> Any:
    tok = tok.strip()
    if tok.startswith('"') and tok.endswith('"'):
        return tok[1:-1]
    if tok in ("true", "false"):
        return tok == "true"
    if tok == "null":
        return None
    try:
        return float(tok) if "." in tok else int(tok)
    except ValueError:
        return tok


def match_cell(expr: str, value: Any) -> bool:
    expr = (expr or "").strip()
    if expr in ("", "-"):
        return True
    m = _RANGE.match(expr)
    if m:
        return value is not None and float(m.group(1)) <= float(value) <= float(m.group(2))
    m = _CMP.match(expr)
    if m:
        op, rhs = m.group(1), _literal(m.group(2))
        if value is None:
            return op == "==" and rhs is None
        try:
            lhs = float(value) if isinstance(rhs, (int, float)) and not isinstance(rhs, bool) else value
        except (TypeError, ValueError):
            return False
        if op == "==":
            return lhs == rhs
        if op == "!=":
            return lhs != rhs
        if rhs is None or isinstance(lhs, str):
            return False
        try:
            return {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt}[op](lhs, rhs)
        except TypeError:
            return False
    options = [_literal(t) for t in re.findall(r'"[^"]*"|[^,]+', expr)]
    return value in options


def _eval_py(table: dict[str, Any], inputs: dict[str, Any]) -> RuleResult:
    outs, rows = [], []
    for row in table["rows"]:
        if all(match_cell(row.get("when", {}).get(n, ""), inputs.get(n)) for n in table["inputs"]):
            outs.append({n: row.get("then", {}).get(n) for n in table["outputs"]})
            rows.append(row["id"])
            if table.get("hit", "first") == "first":
                break
    return RuleResult(outputs=outs, rows=rows, engine="python", inputs=inputs)


def evaluate(body: dict[str, Any], inputs: dict[str, Any], *, engine: str | None = None) -> RuleResult:
    table = body["table"] if "table" in body else body
    clean = {n: inputs.get(n) for n in table["inputs"]}
    clean = {key: None if isinstance(value, float) and not math.isfinite(value) else value for key, value in clean.items()}
    rows = []
    for row in table["rows"]:
        when, eligible = dict(row.get("when", {})), True
        for column, expression in list(when.items()):
            if column not in table["inputs"]:
                raise ValueError("rule condition references an undeclared input")
            if expression is not None and not isinstance(expression, str):
                raise ValueError("rule cells must be unary-expression strings")
            if clean.get(column) is None:
                if not match_cell(expression, None):
                    eligible = False
                    break
                when.pop(column)  # Explicit null/wildcard match already resolved by the harness.
        if eligible:
            rows.append({**row, "when": when})
    table = {**table, "rows": rows}
    if not rows:
        return RuleResult(outputs=[], rows=[], engine="input_guard", inputs=clean)
    if engine != "python":
        try:
            return _eval_zen(table, clean)
        except ImportError:
            pass
    return _eval_py(table, clean)


def validate_table(body: dict[str, Any]) -> list[str]:
    """Lint a rules table: duplicate ids, unknown columns, a missing catch-all row for hit=first."""
    table = body["table"]
    problems = []
    ids = [r["id"] for r in table["rows"]]
    if len(set(ids)) != len(ids):
        problems.append("duplicate row ids")
    for r in table["rows"]:
        for k in r.get("when", {}):
            if k not in table["inputs"]:
                problems.append(f"row {r['id']}: unknown input {k}")
        for k in r.get("then", {}):
            if k not in table["outputs"]:
                problems.append(f"row {r['id']}: unknown output {k}")
    if table.get("hit", "first") == "first" and not any(not any(r.get("when", {}).values()) for r in table["rows"]):
        problems.append("hit=first table has no catch-all row")
    return problems
