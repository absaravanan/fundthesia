"""Code-rendered event alerts (M3). Numbers and citations come from evidence; nothing is free text from a model
except the verified claim and the reader's takes, which passed T1–T2.

Investment: event → why it matters → tickers ± direction → thesis touched → action → confidence → sources.
AI team: what it is → how it compares → adopt / trial / ignore → how to try → sources.
"""

from __future__ import annotations

from typing import Any

DIR_SIGN = {"long": "+", "investor": "+", "supplier": "+", "partner": "+", "customer": "+", "short": "−",
            "competitor": "−"}


def audience_view(insight: Any, audience: str, *, presentation="generic"):
    """Expose only the requested take and keep portfolio context out of other audiences' prompts/renderers."""
    from copy import deepcopy
    from types import SimpleNamespace
    keys = ("id", "pack", "namespace", "revision", "claim", "tier", "technical_detail", "confidence", "evidence_ids",
            "field_status", "falsifier", "exposure_paths", "thesis_impacts", "forecast", "data_limitations", "coverage_gaps")
    data = {key: deepcopy(getattr(insight, key, None)) for key in keys}
    data["audience_takes"] = {audience: deepcopy((insight.audience_takes or {}).get(audience, {}))}
    features = getattr(insight, "features", None) or {}
    data["features"] = {"contested": bool(features.get("contested")),
                        "source_tier": "social" if features.get("source_tier") == "social" else None,
                        "review_numbers": bool(features.get("review_numbers"))}
    if presentation != "investment":
        data.update(exposure_paths=[], thesis_impacts=[], forecast=None, falsifier=None,
                    coverage_gaps=[], data_limitations=["Additional limitations are not available in this audience view."]
                    if data["data_limitations"] or data["coverage_gaps"] else [])
        data["field_status"] = {key: value for key, value in (data["field_status"] or {}).items()
                                if key not in ("forecast", "thesis_impacts", "falsifier")}
        takes = data["audience_takes"][audience]
        data["audience_takes"] = {audience: {key: takes[key] for key in ("adopt", "how_to_try") if key in takes}}
    return SimpleNamespace(**data)


def claim_caveat(insight):
    features = getattr(insight, "features", None) or {}
    reasons = []
    if features.get("contested"):
        reasons.append("Verification could not establish full support for this claim.")
    if features.get("source_tier") == "social":
        reasons.append("The available support is from social sources.")
    if features.get("review_numbers"):
        reasons.append("Some figures require review and may be approximate.")
    return " ".join(reasons) or "This claim has unresolved verification limitations."


def _sources(insight: Any, evidence: dict[str, Any]) -> list[str]:
    out = []
    for i, eid in enumerate(insight.evidence_ids[:5], 1):
        ev = evidence.get(eid)
        if ev is None:
            continue
        date = (ev.published_at or ev.available_at)
        out.append(f"[{i}] {ev.url or ev.producer} ({date.date().isoformat() if date else 'n.d.'}) {{{eid}}}")
    return out


def audience_presentation(db, audience: str) -> str:
    from services.workspaces.runtime import resolved_settings
    return next((item["presentation"] for item in resolved_settings(db, allow_archived=True)["audiences"] if item["id"] == audience), "generic")


def action_block(insight: Any, audience: str, *, presentation: str = "generic") -> dict[str, Any]:
    takes = insight.audience_takes or {}
    decision = (getattr(insight, "features", None) or {}).get("research_decision")
    if decision:
        assessment = next((item for item in decision.get("audiences", []) if item.get("audience") == audience), {})
        return {"kind": presentation, "suggested": assessment.get("next_action"),
            "reason": assessment.get("reason"), "falsifier": insight.falsifier, "tickers": [],
            "decision_owner": "model", "questions": takes.get(audience, {}).get("questions", [])}
    if presentation == "investment":
        held = [p for p in insight.exposure_paths if p.get("held")]
        return {"kind": "investment",
                "suggested": "review position" if held else "add to watch",
                "tickers": [{"ticker": p["ticker"], "sign": DIR_SIGN.get(p.get("direction"), "±"), "held": p.get("held")}
                            for p in insight.exposure_paths[:6]],
                "falsifier": insight.falsifier, "follow_up": bool(insight.falsifier),
                "questions": takes.get(audience, {}).get("questions", [])}
    if presentation == "technical":
        return {"kind": "technical", "verdict": takes.get(audience, {}).get("adopt", "n/a"),
                "how_to_try": takes.get(audience, {}).get("how_to_try")}
    return {"kind": audience, "suggested": takes.get(audience, {}).get("action", "review finding"),
            "questions": takes.get(audience, {}).get("questions", [])}


def render(insight: Any, audience: str, evidence: dict[str, Any], *, presentation: str = "generic") -> tuple[str, str]:
    takes = insight.audience_takes or {}
    title = f"[{insight.tier or '?'}] {insight.claim}"
    lines: list[str] = []
    if presentation == "investment":
        lines.append(f"**What happened.** {insight.claim}")
        why = takes.get(audience, {}).get("what_it_means")
        if why:
            lines.append(f"**Why it matters.** {why}")
        if insight.exposure_paths:
            ticks = ", ".join(f"{p['ticker']} {DIR_SIGN.get(p.get('direction'), '±')}{' (held)' if p.get('held') else ''}"
                              for p in insight.exposure_paths[:6])
            lines.append(f"**Tickers.** {ticks}")
        if insight.thesis_impacts:
            th = "; ".join(f"{t['thesis']} {t['impact']}" for t in insight.thesis_impacts[:4])
            lines.append(f"**Theses.** {th}")
        act = action_block(insight, audience, presentation=presentation)
        lines.append(f"**Action.** {act['suggested']}" + (f"; falsifier: {insight.falsifier}" if insight.falsifier else ""))
    elif presentation == "technical":
        lines.append(f"**What it is.** {insight.claim}")
        if insight.technical_detail:
            lines.append(f"**Detail.** {insight.technical_detail}")
        ai = takes.get(audience, {})
        lines.append(f"**Verdict.** {ai.get('adopt', 'n/a')}" + (f" — how to try: {ai['how_to_try']}"
                                                                if ai.get("how_to_try") else ""))
    else:
        lines.append(f"**Finding.** {insight.claim}")
        if insight.technical_detail:
            lines.append(f"**Detail.** {insight.technical_detail}")
        take = takes.get(audience, {})
        for field, label in (("what_it_means", "Implications"), ("summary", "Summary"), ("action", "Action")):
            if take.get(field):
                lines.append(f"**{label}.** {take[field]}")
    lines.append(f"**Confidence.** {insight.confidence:.0%}" if insight.confidence is not None else "")
    if insight.data_limitations or insight.coverage_gaps:
        lines.append("**Limits.** " + "; ".join([*insight.data_limitations, *[g.get("reason", str(g)) if isinstance(g, dict)
                                                                              else str(g) for g in insight.coverage_gaps]][:4]))
    src = _sources(insight, evidence)
    if src:
        lines.append("**Sources.**\n" + "\n".join(src))
    return title[:300], "\n\n".join(x for x in lines if x)
