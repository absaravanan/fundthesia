"""Explicit technical display fields; projection never grants access to an original source."""
from __future__ import annotations

import math

CORE = tuple("id insight_id story_id namespace pack type type_version claim entities citations evidence_ids technical_detail novelty_note themes tier status revision supersedes_id change_kind available_at published_at run_id created_at observed_at observation_basis current_for_story newer_history_unavailable".split())
FINANCIAL_EMPTY = {"exposure_paths": [], "thesis_impacts": [], "forecast": None, "falsifier": None, "swing_factor": None,
                   "tier_rationale": None, "debate_ref": None, "coverage_gaps": []}


def route(value):
    if not isinstance(value, dict):
        return None
    decision = value.get("decision")
    return {"decision": decision} if decision in ("alert", "digest", "suppress", "held") else None


def _score(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and 0 <= number <= 1 else None


def technical(data, *, audience="ai_team"):
    """Keep selected fields and typed scalar diagnostics; future nested financial fields are not inherited."""
    out = {key: data[key] for key in CORE if key in data}
    if "citations" in out:
        citations = out["citations"] if isinstance(out["citations"], list) else []
        out["citations"] = [{key: citation[key] for key in ("text", "quote", "entity", "status", "reason", "ev")
                             if key in citation} for citation in citations if isinstance(citation, dict)]
    for key, value in FINANCIAL_EMPTY.items():
        if key in data:
            out[key] = list(value) if isinstance(value, list) else value
    if "confidence" in data:
        out["confidence"] = _score(data["confidence"])
    if "features" in data:
        original = data["features"] if isinstance(data["features"], dict) else {}
        features = {key: original[key] for key in ("abstained", "duplicate", "in_window", "contested") if type(original.get(key)) is bool}
        if original.get("source_tier") in ("filing", "official", "staff", "press", "social"):
            features["source_tier"] = original["source_tier"]
        count = original.get("corroboration")
        if type(count) is int and 0 <= count <= 2147483647:
            features["corroboration"] = count
        if "novelty" in original:
            features["novelty"] = _score(original["novelty"])
        out["features"] = features
    if "field_status" in data:
        states = data["field_status"] if isinstance(data["field_status"], dict) else {}
        out["field_status"] = {key: states[key] for key in ("claim", "audience_takes") if states.get(key) in ("publishable", "caveated", "blocked", "absent")}
    if "audience_takes" in data:
        takes = data["audience_takes"] if isinstance(data["audience_takes"], dict) else {}
        ai = takes.get(audience)
        ai = ai if isinstance(ai, dict) else {}
        out["audience_takes"] = {audience: {"adopt": ai.get("adopt") if ai.get("adopt") in ("adopt", "trial", "ignore") else None,
            "how_to_try": ai.get("how_to_try") if isinstance(ai.get("how_to_try"), str) else None}}
    if "data_limitations" in data:
        out["data_limitations"] = ["Additional limitations are unavailable in this audience view."] if data.get("data_limitations") or data.get("coverage_gaps") else []
    if "why_flagged" in data:
        why = data["why_flagged"]
        routing = why.get("routing") if isinstance(why, dict) else None
        out["why_flagged"] = {"routing": {audience: route(routing.get(audience))}} if isinstance(routing, dict) else None
    if "newer_revision" in data:
        out["newer_revision"] = technical(data["newer_revision"], audience=audience) if isinstance(data["newer_revision"], dict) else None
    return out


def selection(db, principal, requested=None):
    from services.workspaces.runtime import resolved_settings
    body = resolved_settings(db, allow_archived=True)
    granted = set(principal.audiences)
    definitions = {item["id"]: item for item in body["audiences"]}
    selected = requested or (body["default_audience"] if body["default_audience"] in granted else next((key for key in definitions if key in granted), None))
    if selected not in granted or selected not in definitions:
        raise PermissionError("audience outside workspace membership scope")
    portfolio = any(view["enabled"] and view["capability"] == "portfolio" for view in body["views"])
    return selected, portfolio and definitions[selected]["presentation"] == "investment"


def project(db, data, *, principal, audience=None):
    selected, financial = selection(db, principal, audience)
    if not financial:
        result = technical(data, audience=selected)
        if "evidence_ids" in result:
            from services.evidence.store import get_many
            rows = get_many(db, result["evidence_ids"])
            result["evidence_ids"] = [eid for eid in result["evidence_ids"] if eid in rows and rows[eid].producer != "code:exposure-score/v1"]
        return result
    result = {key: value for key, value in data.items() if key != "history"}
    if "audience_takes" in result:
        result["audience_takes"] = {selected: (data.get("audience_takes") or {}).get(selected, {})}
    return result
