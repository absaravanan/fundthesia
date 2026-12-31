"""L3 agent trajectories (HARNESS §3.7): run each scenario in ``data/eval/trajectories.json`` at least three times
through the real agent runtime and check the tools actually executed (read from the hash-chained audit log, not
from the model's claims) with ``trajectory_ok`` (+ order when the scenario says so).

Scenarios may also declare ``expect: {plan_status, max_nudges}`` to regression-test planning behaviour.

Modes: ``cache_only`` (default; models answer from the LLM cache, a miss abstains and the run scores 0 with the miss
reported) and ``scripted`` (a FakeProvider replays the scenario's ``script`` — tests and ``eval --scripted`` on a
fresh database; never used to report model quality).
"""

from __future__ import annotations

import json
import os
from typing import Any

from sqlalchemy import select

from db.base import SessionLocal
from db.config_models import AuditLog
from services.evals.gate import check_trajectory, load_scenarios

MIN_RUNS = 3


def _subst(v: Any, ctx: dict[str, Any]) -> Any:
    if isinstance(v, str):
        for k, x in ctx.items():
            v = v.replace("{" + k + "}", str(x))
        return v
    if isinstance(v, dict):
        return {k: _subst(x, ctx) for k, x in v.items()}
    if isinstance(v, list):
        return [_subst(x, ctx) for x in v]
    return v


def scripted_provider(scenario: dict[str, Any], ctx: dict[str, Any]):
    from services.llm.providers import FakeProvider, ProviderResponse

    rounds = _subst(scenario["script"], ctx)

    def reply(req):
        n_tool_msgs = sum(1 for m in req.messages if m.get("role") == "tool")
        done, seen = 0, 0
        while done < len(rounds) and seen + len(rounds[done]) <= n_tool_msgs:
            seen += len(rounds[done])
            done += 1
        if done < len(rounds):
            calls = [{"id": f"call_{c['name']}_{done}_{i}", "name": c["name"], "args": c.get("args", {})}
                     for i, c in enumerate(rounds[done])]
            return ProviderResponse(content="", finish_reason="tool_calls", tool_calls=calls)
        return ProviderResponse(content="Done (scripted trajectory run).", finish_reason="stop")

    return FakeProvider(reply)


def check_planning(res: dict[str, Any], scenario: dict[str, Any]) -> dict[str, Any]:
    """Optional scenario ``expect``: ``plan_status`` (none|complete|incomplete or a list of allowed values) and
    ``max_nudges`` (stop-hook sends-back allowed in the run)."""
    expect = scenario.get("expect") or {}
    problems = []
    want = expect.get("plan_status")
    if want is not None:
        allowed = [want] if isinstance(want, str) else list(want)
        if res.get("plan_status") not in allowed:
            problems.append(f"plan_status {res.get('plan_status')} not in {allowed}")
    if expect.get("max_nudges") is not None and int(res.get("plan_nudges") or 0) > int(expect["max_nudges"]):
        problems.append(f"plan_nudges {res.get('plan_nudges')} > {expect['max_nudges']}")
    return {"planning_ok": not problems, **({"planning_problems": problems} if problems else {})}


def executed_tools(run_id: str) -> list[str]:
    with SessionLocal() as db:
        rows = db.execute(select(AuditLog).where(AuditLog.action.like("op:%")).order_by(AuditLog.seq)).scalars()
        return [r.target for r in rows if (r.detail or {}).get("run_id") == run_id and r.outcome == "ok"]


def default_context() -> dict[str, Any]:
    from db.insight_models import Insight

    with SessionLocal() as db:
        iid = db.execute(select(Insight.id).order_by(Insight.created_at.desc()).limit(1)).scalar_one_or_none()
    return {"insight_id": iid} if iid else {}


async def run_scenarios(*, runs: int = MIN_RUNS, scripted: bool = False, context: dict[str, Any] | None = None,
                        scenarios: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    from services.agents_v2.runner import run_agent
    from services.llm import gateway

    runs = max(runs, MIN_RUNS)
    ctx = context if context is not None else default_context()
    out: dict[str, Any] = {}
    prev_mode = os.environ.get("LLM_MODE")
    for s in scenarios or load_scenarios():
        needs = [k for k in ("insight_id",) if "{" + k + "}" in json.dumps(s)]
        if any(k not in ctx for k in needs):
            out[s["id"]] = {"score": None, "skipped": f"needs {needs} and the database has none"}
            continue
        results = []
        for _ in range(runs):
            if scripted:
                prov = scripted_provider(s, ctx)
                gateway.reset_providers()
                gateway.set_provider("fake", prov)
                gateway.set_provider("openrouter", prov)
                os.environ["LLM_MODE"] = "live"
            try:
                res = await run_agent(s["agent"], _subst(s["message"], ctx))
            except Exception as exc:  # noqa: BLE001 - a crashed run is a failed trajectory
                results.append({"ok": False, "error": str(exc)[:200], "calls": []})
                continue
            finally:
                if scripted:
                    gateway.reset_providers()
                    if prev_mode is None:
                        os.environ.pop("LLM_MODE", None)
                    else:
                        os.environ["LLM_MODE"] = prev_mode
            calls = executed_tools(res["run_id"])
            chk = {**check_trajectory(calls, s), **check_planning(res, s)}
            chk["ok"] = bool(chk.get("ok")) and chk.get("planning_ok", True)
            results.append({**chk, "tools": calls, "abstained": res.get("abstained"),
                            "plan_status": res.get("plan_status"), "plan_nudges": res.get("plan_nudges")})
        oks = [r["ok"] for r in results]
        out[s["id"]] = {"agent": s["agent"], "runs": len(results), "score": round(sum(oks) / len(oks), 4),
                        "results": results, "mode": "scripted" if scripted else os.getenv("LLM_MODE", "cache_only")}
    scored = [v["score"] for v in out.values() if v.get("score") is not None]
    return {"scenarios": out, "mean_score": round(sum(scored) / len(scored), 4) if scored else None}
