"""Event alert text by the ``alert_writer`` agent (writer tier, FEATURES M6), with code checks on its output and the
code renderer as the fallback.

    prefetched evidence pack → alert_writer → T1 (every line cites a pack id; unknown ids stripped) → T2 (verbatim
    quotes, number drift, dates ≤ as_of, tickers on the map) → T3 (cross-family judge) → T4 (no probability when the
    forecast is not publishable; caveat banner when the claim is caveated) → footnotes rendered by code

Any failure, abstention or budget stop falls back to :func:`services.insights.products.alert.render` (``writer=code``)
with the reason recorded. Also produces the PM **questions to ask** (I9): 1–2 diligence questions tied to the
falsifier, from the writer when they mention the falsifier's terms, else derived by code from the falsifier.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from services.insights import agent_call
from services.insights.followups import keywords
from services.insights.products import alert as alert_render
from services.llm.types import Abstain
from services.verify import citations as t1
from services.verify import dates as t2_dates

HEADING = re.compile(r"^\s*(#{1,4}\s|\*\*[^*]+\*\*\s*$)")
PROB = re.compile(r"\bp\s*[=:]\s*0?\.\d+|\bprobabilit|\b\d{1,3}\s?%\s+(?:chance|likely|probability)", re.IGNORECASE)
QUOTE = re.compile(r"[\"“]([^\"”]{12,})[\"”]")
FOOTER = "_Research, not investment advice._"

SECTION_LABELS = {"event", "what happened", "why it matters", "tickers", "thesis touched", "theses", "action",
                  "confidence", "sources", "limits", "what it is", "how it compares", "adopt / trial / ignore",
                  "how to try", "questions", "questions to ask", "detail", "verdict"}
MAX_CLAIMS = 50


def _section_label(line):
    return bool(HEADING.match(line)) and line.strip().strip("#* :.").casefold() in SECTION_LABELS




def _ev_text(ev: Any) -> str:
    v = ev.value
    return v if isinstance(v, str) else (v.get("text") if isinstance(v, dict) and "text" in v else str(v))


def brief(ins: Any, audience: str, evs: dict[str, Any], *, presentation: str = "generic") -> str:
    fmt = ("event, why it matters, tickers ±, thesis touched, action, confidence; then 1-2 diligence questions tied "
           "to the falsifier" if presentation == "investment" else "what it is, how it compares, adopt/trial/ignore, how to try" if presentation == "technical" else "finding, implications, action, confidence and sources")
    pack = "\n".join(f"[{eid}] {_ev_text(ev)[:500]}" for eid, ev in evs.items())
    return (f"Write the {audience} alert ({fmt}). Cite full pack evidence IDs on every factual line, custom title and question; use only numbers in the pack. Only fixed section labels may be uncited headings.\n"
            f"Verified claim: {ins.claim}\nTier: {ins.tier}\nExposure: "
            f"{[(p['ticker'], p.get('direction'), p.get('held')) for p in (ins.exposure_paths or [])[:6]]}\n"
            f"Theses: {ins.thesis_impacts}\nFalsifier: {ins.falsifier}\nTakes: {(ins.audience_takes or {}).get(audience)}\n"
            f"Confidence: {ins.confidence}\nField status: {ins.field_status}\nEvidence pack:\n{pack}\n"
            'Return JSON {"title": "...", "body": "markdown", "questions": ["...", "..."]}.')


def check(body: str, *, ins: Any, evs: dict[str, Any], as_of: datetime, allowed_tickers: set[str]
          ) -> tuple[str, list[str]]:
    """T1–T2 and the T4 field rule on writer text. Returns (cleaned body, problems)."""
    pack = set(evs)
    body, removed = t1.strip_unknown(body, pack)
    problems = [f"t1_unknown_ids:{len(removed)}"] if removed else []
    for line in (body or "").splitlines():
        if not line.strip() or _section_label(line):
            continue
        if not any(e in pack for e in t1.EV.findall(line)):
            problems.append(f"t1_uncited:{line.strip()[:60]}")
    from services.verify.prose_checks import check_claims
    try:
        claims, _, groups = claim_inputs(body, evs)
        checked = check_claims(claims, groups, {eid: value.value for eid, value in evs.items()}, as_of=as_of)
        for failure in checked["failures"]:
            problems.append(f"t2_claim:{failure['claim_index']}:" + ",".join(failure["checks"]))
    except ValueError:
        problems.append("t2_complete_claim_checks_unavailable")
    allowed = {a.upper() for a in allowed_tickers} | {p["ticker"].upper() for p in ins.exposure_paths or []}
    off = t2_dates.off_map_tickers(t1.EV.sub("", body), allowed)
    if off:
        problems.append("t2_off_map:" + ",".join(off[:3]))
    if (ins.field_status or {}).get("forecast") != "publishable" and PROB.search(body):
        problems.append("t4_forecast_not_publishable")
    return body, problems


def _writer_model(result):
    from services.verify.provenance import agent_model
    return agent_model(result)


def claim_inputs(body, evs):
    claims, quotes, groups = [], [], []
    for line in body.splitlines():
        if not line.strip() or _section_label(line):
            continue
        text = t1.EV.sub("", line).strip()
        if not any(character.isalnum() for character in text):
            continue
        ids = list(dict.fromkeys(t1.EV.findall(line)))
        if not ids or any(eid not in evs for eid in ids):
            raise ValueError("alert claim evidence unavailable")
        claims.append(text)
        quotes.append([_ev_text(evs[eid]) for eid in ids])
        groups.append(ids)
    if not claims or len(claims) > MAX_CLAIMS:
        raise ValueError("alert complete claim inventory exceeds its bound")
    return claims, quotes, groups


async def t3(body: str, evs: dict[str, Any], *, ref: dict[str, Any], view: Any = None,
             writer_model: str | None = None, observation=None) -> list[str]:
    from services.verify import judge as t3_judge

    try:
        claims, quotes, groups = claim_inputs(body, evs)
    except ValueError:
        return ["t3_claim_evidence_unavailable"]
    if writer_model is None:
        return ["t3_writer_model_unavailable"]
    verdict = await t3_judge.judge(claims, [], ref=ref, writer_profile="writer", view=view,
                                   writer_models=[writer_model], claim_evidence=quotes)
    if isinstance(verdict, Abstain):
        return [f"t3_abstain:{verdict.reason}"]
    if any(issue.claim_index >= len(claims) for issue in verdict.issues):
        return ["t3_invalid_claim_index"]
    problems = [f"t3_{issue.type}:{issue.claim_index}" for issue in verdict.issues]
    if not problems and observation is not None:
        from db.base import SessionLocal
        from db.types import sha256
        from services.verify.judge_receipts import require_call
        result = {"writer_model": writer_model, "judge_model": verdict._judge_model,
            "judge_call_id": verdict._judge_call_id, "judge_run_id": ref.get("run_id"), "issues": [],
            "checked_lines": len(claims), "claim_evidence_ids": groups,
            "claim_binding_sha256": sha256({"claims": claims, "quotes": quotes}),
            "input_sha256": sha256(t3_judge.inputs_for(claims, [], writer_models=[writer_model], claim_evidence=quotes))}
        try:
            with SessionLocal() as db:
                require_call(db, result, model=writer_model, claims=claims, quotes=quotes)
        except (ValueError, PermissionError):
            return ["t3_result_binding_unavailable"]
        observation.update(result)
    return problems


def code_questions(ins: Any) -> list[str]:
    if not ins.falsifier:
        return []
    f = ins.falsifier.strip().rstrip(".")
    qs = [f"What would we need to see, and by when, to confirm or rule out: {f[0].lower() + f[1:]}?"]
    held = [p["ticker"] for p in (ins.exposure_paths or []) if p.get("held")]
    if held:
        qs.append(f"If that happens, how much of our {held[0]} position rests on this, and what is the exit trigger?")
    else:
        qs.append(f"Which source would report it first if {f[0].lower() + f[1:]}, and who checks it?")
    return [q[:300] for q in qs]


def tied_to_falsifier(questions: list[Any], falsifier: str | None) -> list[str]:
    kws = set(keywords(falsifier or "", 12))
    out = [str(q)[:300] for q in questions if isinstance(q, str) and q.strip().endswith("?")
           and kws & set(keywords(q, 30))]
    return out[:2]


async def write(ins: Any, audience: str, evs: dict[str, Any], *, as_of: datetime, allowed_tickers: set[str],
                use_writer: bool = True, run_id: str | None = None, clock: Any = None, budget_usd: float | None = None,
                ref: dict[str, Any] | None = None, view: Any = None, render: bool = True) -> dict[str, Any]:
    from db.base import SessionLocal
    model_owned = bool((getattr(ins, "features", None) or {}).get("research_decision"))
    with SessionLocal() as db:
        presentation = alert_render.audience_presentation(db, audience)
        ins = alert_render.audience_view(ins, audience, presentation=presentation)
        if presentation != "investment":
            allowed_tickers = set()
            evs = {eid: ev for eid, ev in evs.items() if ev.producer != "code:exposure-score/v1"}
            ins.evidence_ids = [eid for eid in ins.evidence_ids if eid in evs]
    if model_owned:
        ins.exposure_paths, ins.thesis_impacts = [], []
        evs = {eid: ev for eid, ev in evs.items() if ev.kind == "quote" and ev.source_item_id}
        ins.evidence_ids = [eid for eid in ins.evidence_ids if eid in evs]
    title, body = alert_render.render(ins, audience, evs, presentation=presentation)
    out: dict[str, Any] = {"title": title, "body": body, "writer": "code", "fallback": None,
                           "questions": code_questions(ins) if presentation == "investment" and not model_owned else []}
    if not use_writer:
        out["fallback"] = "writer_off"
        return out
    res, why = await agent_call.call("alert_writer", brief(ins, audience, evs, presentation=presentation), evidence_pack=list(evs),
                                     clock=clock, parent_run=run_id, budget_usd=budget_usd, view=view)
    if res is None:
        out["fallback"] = why
        return out
    parsed = agent_call.parse_json(res["answer"]) or {}
    raw_body = parsed.get("body") if parsed else res["answer"]
    if not isinstance(raw_body, str):
        out["fallback"] = "format"
        return out
    w_body = raw_body.strip()
    if not w_body:
        out["fallback"] = "empty"
        return out
    proposed_title = parsed.get("title") or title
    if (not isinstance(proposed_title, str) or len(proposed_title.strip()) > 300
            or "\n" in proposed_title or "\r" in proposed_title or len(w_body) > 50000):
        out["fallback"] = "format"
        return out
    w_title = proposed_title.strip() or title
    if model_owned:
        questions = [q for q in (parsed.get("questions") or []) if isinstance(q, str) and 0 < len(q) <= 1000][:2]
    else:
        questions = tied_to_falsifier(parsed.get("questions") or [], ins.falsifier) if presentation == "investment" else []
    w_body, problems = check(w_body, ins=ins, evs=evs, as_of=as_of, allowed_tickers=allowed_tickers)
    extra = [*([w_title] if w_title != title else []), *questions]
    if extra:
        _, extra_problems = check("\n".join(extra), ins=ins, evs=evs, as_of=as_of, allowed_tickers=allowed_tickers)
        problems.extend(extra_problems)
    observation = {}
    checked_text = "\n".join([*extra, w_body])
    if not problems:
        problems = await t3(checked_text, evs, ref=ref or {"agent": "alert_writer", "run_id": run_id or res.get("run_id")}, view=view,
                            writer_model=_writer_model(res), observation=observation)
    if problems:
        out["fallback"] = "checks"
        out["problems"] = problems[:8]
        return out
    from services.verify.prose_checks import check_claims
    checked_claims, _, checked_groups = claim_inputs(checked_text, evs)
    deterministic = check_claims(checked_claims, checked_groups, {eid: value.value for eid, value in evs.items()}, as_of=as_of)
    if deterministic["status"] != "passed":
        out["fallback"] = "checks"
        out["problems"] = ["complete deterministic alert checks failed"]
        return out
    verification = {"format": "alert-writer-verification/v2", "as_of": as_of.isoformat(),
        "writer": {key: res[key] for key in ("run_id", "answer_model", "answer_call_id", "answer")},
        "judge": observation, "code_checks": deterministic, "checked_text": checked_text, "source_ids": sorted(evs), "render": render}
    if (ins.field_status or {}).get("claim") == "caveated":
        w_body = f"**Caveat.** {alert_render.claim_caveat(ins)}\n\n" + w_body
    if render:  # own short session, opened only after every LLM call has returned
        from db.base import SessionLocal
        from services.evidence.render import render_footnotes

        with SessionLocal() as db:
            rendered = render_footnotes(db, w_body)
            if rendered["stripped"]:
                out["fallback"] = "render_authority"
                return out
            w_body = rendered["text"]
    if len(w_body) + len(FOOTER) + 2 > 50000:
        out["fallback"] = "render_bound"
        return out
    out.update({"title": w_title, "body": f"{w_body}\n\n{FOOTER}", "writer": "alert_writer",
                "verification": verification})
    if presentation == "investment":
        out["questions"] = questions or out["questions"]
    from db.types import sha256
    from services.evidence.store import put
    with SessionLocal() as db:
        value = {"format": "workspace-alert-verification/v1", "body_digest": sha256(out["body"]),
            "title_digest": sha256(out["title"]), "questions_digest": sha256(out["questions"]),
            "audience": audience, "writer_model": res.get("answer_model"), "writer_call_id": res.get("answer_call_id"),
            "judge_digest": sha256(observation), "checks_digest": sha256(deterministic)}
        proof = put(db, kind="feature", value=value, producer="code:alert-verification/v1", available_at=as_of,
                    inputs=sorted(evs), run_id=run_id)
        out["verification"] = {"authority_evidence_id": proof.id, **value}
        db.commit()
    return out
