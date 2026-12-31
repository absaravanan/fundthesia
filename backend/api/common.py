"""Shared helpers for the HTTP API: as-of parsing (replay mode), the write guard (reviewer mode), and the
``InsightCard`` projection used by Overview, Portfolio, Trends, Theses, Directory and search (UI_DESIGN §5–6)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, HTTPException
from sqlalchemy import select

from db.insight_models import Debate, StoryTimeline, WhyFlagged
from services.auth import Principal, current_principal

VISIBLE = ("verified", "caveated", "published")
ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def parse_as_of(as_of: str | None) -> datetime:
    """``as_of`` query parameter → aware datetime; absent means now. A date means end of that day (UTC)."""
    if not as_of:
        return datetime.now(timezone.utc)
    try:
        d = datetime.fromisoformat(as_of)
    except ValueError as exc:
        raise HTTPException(422, f"as_of must be ISO-8601, got {as_of!r}") from exc
    if len(as_of) == 10:
        d = d.replace(hour=23, minute=59, second=59)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def writer(p: Principal = Depends(current_principal)) -> Principal:
    """Side-effecting routes: reviewer-mode (read-only) principals are refused, whatever their role."""
    if p.read_only:
        raise HTTPException(403, "read-only user (reviewer mode)")
    return p


def operator(p: Principal = Depends(writer)) -> Principal:
    if not p.at_least("operator"):
        raise HTTPException(403, "requires role operator")
    return p


def sort_key(i: Any, audience: str | None = None) -> tuple:
    features = getattr(i, "features", None) or {}
    decision = (features.get("audience_selection") or {}).get(audience) if audience else None
    decision = decision or features.get("research_decision")
    if decision:
        return (0, -float(decision.get("score", 0)), 0, -(i.available_at.timestamp() if i.available_at else 0))
    ok = i.order_key or [0, 0, 0]
    ok = list(ok) + [0] * (3 - len(ok))
    return (ORDER.get(i.tier, 9), -(ok[0] or 0), -(ok[1] or 0), -(i.available_at.timestamp() if i.available_at else 0))


def resolve_audience(db, principal: Principal, requested: str | None = None) -> str:
    from db.workspace_models import Workspace
    from services.workspaces import active_config
    workspace = db.get(Workspace, principal.workspace_id)
    settings = active_config(db, workspace).body
    configured = {a["id"] for a in settings["audiences"]}
    granted = [a for a in principal.audiences if a in configured]
    if requested is not None:
        if requested not in granted:
            raise HTTPException(403, "audience outside workspace membership scope")
        return requested
    if settings["default_audience"] in granted:
        return settings["default_audience"]
    if granted:
        return granted[0]
    raise HTTPException(403, "workspace membership has no audience access")


def audience_definition(db, audience=None):
    from services.workspaces.runtime import resolved_settings
    body = resolved_settings(db, allow_archived=True)
    selected = audience or body["default_audience"]
    return next((item for item in body["audiences"] if item["id"] == selected), {"id": selected, "name": selected, "presentation": "generic", "insight_types": [], "lanes": {}})


def cards(db, rows: list[Any], *, audience: str | None = None) -> list[dict[str, Any]]:
    """Project insights to cards: tier, badges, chips, why-line from the stored engine trace (never regenerated)."""
    definition = audience_definition(db, audience)
    audience = definition["id"]
    from services.workspaces.runtime import resolved_settings
    financial = definition["presentation"] == "investment" and any(
        view["enabled"] and view["capability"] == "portfolio" for view in resolved_settings(db, allow_archived=True)["views"])
    ids = [r.id for r in rows]
    wfs = {w.insight_id: w for w in db.execute(select(WhyFlagged).where(WhyFlagged.insight_id.in_(ids))).scalars()} \
        if ids else {}
    debated = {d.insight_id: d for d in db.execute(select(Debate).where(Debate.insight_id.in_(ids))).scalars()} \
        if ids else {}
    sids = list({r.story_id for r in rows})
    markers: dict[str, str] = {}
    if sids:
        for t in db.execute(select(StoryTimeline).where(StoryTimeline.story_id.in_(sids))
                            .order_by(StoryTimeline.at)).scalars():
            markers[t.story_id] = t.marker or markers.get(t.story_id, "")
    out = []
    for r in rows:
        wf = wfs.get(r.id)
        f = r.features or {}
        assessment = f.get("research_decision") or {}
        audience_priority = next((entry.get("priority") for entry in assessment.get("audiences", [])
                                  if entry.get("audience") == audience), None)
        historical = (r.namespace or "").startswith("replay:")
        badges = ["HISTORICAL"] if historical else []
        if not historical and r.change_kind == "new" and markers.get(r.story_id) in (None, "", "new"):
            badges.append("NEW")
        if not historical and markers.get(r.story_id) == "rising":
            badges.append("RISING")
        if r.status == "caveated" or "caveated" in (r.field_status or {}).values():
            badges.append("CAVEATED")
        d = debated.get(r.id)
        if f.get("contested") or (d is not None and (d.judge or {}).get("contested")):
            badges.append("CONTESTED")
        if r.change_kind in ("update", "correction", "retraction"):
            badges.append(r.change_kind.upper())
        take = (r.audience_takes or {}).get(audience) or {}
        if not financial:
            from services.insights.audience_projection import technical
            take = technical({"audience_takes": {audience: take}}, audience=audience)["audience_takes"][audience]
        why = None
        if wf is not None:
            why = {"row": (wf.materiality or {}).get("row"), "rationale": (wf.materiality or {}).get("rationale"),
                   "route": (wf.routing or {}).get(audience)}
        if not financial and why:
            from services.insights.audience_projection import route
            why = {"route": route(why.get("route"))}
        out.append({
            "id": r.id, "sample": r.id.startswith("smp_") or bool(f.get("sample")), "type": r.type,
            "tier": audience_priority or r.tier, "priority_origin": "model" if assessment else "legacy",
            "claim": r.claim, "status": r.status, "badges": badges,
            "entities": r.entities[:6], "exposure": r.exposure_paths[:4] if financial else [], "theses": r.thesis_impacts[:4] if financial else [],
            "take": take, "verdict": (take.get("adopt") or "").upper() or None if definition["presentation"] == "technical" else None,
            "forecast": ({k: v for k, v in r.forecast.items() if k != "p"} if financial and r.forecast else None),
            "why": why, "sources": f.get("corroboration") or f.get("independent_sources"),
            "lead_days": f.get("lead_days") if financial else None, "revision": r.revision, "change_kind": r.change_kind,
            "available_at": r.available_at.isoformat() if r.available_at else None,
            "debate": {"lean": (d.judge or {}).get("lean"), "shadow": d.shadow} if financial and d is not None else None,
        })
    return out
