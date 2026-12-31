"""Retained declared paths and typed positive holdings; missing observations remain unknown."""
import math
from datetime import date

from sqlalchemy import select

from db.data_models import Evidence
from db.kg_models import Edge, Node
from services.insights.retained import active, at
from services.kg.queries import default_fund


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def holding(db, edge, cutoff):
    attrs = edge.attrs or {}
    raw, unit = attrs.get("weight"), attrs.get("weight_unit")
    value = None
    ev = db.get(Evidence, edge.source_ev) if edge.source_ev else None
    try:
        period = date.fromisoformat(attrs.get("holdings_as_of"))
    except (ValueError, TypeError):
        return None
    if (ev is None or ev.available_at is None or ev.available_at > cutoff or ev.created_at > cutoff
            or period > cutoff.date() or not finite(raw) or unit not in ("percent", "fraction")
            or attrs.get("weight_basis") not in ("portfolio_nav", "net_assets", "gross_exposure")):
        return None
    expected = {"subject": edge.src, "instrument": edge.dst, "metric": "holding_weight", "period": period.isoformat(),
        "unit": unit, "weight_basis": attrs["weight_basis"]}
    observed = ev.value if isinstance(ev.value, dict) else {}
    if any(observed.get(key) != val for key, val in expected.items()) or not finite(observed.get("value")):
        return None
    if not math.isclose(observed["value"], raw, rel_tol=1e-9, abs_tol=1e-12):
        return None
    value = raw / 100 if unit == "percent" else raw
    return value if 0 < value <= 1 else None


def measure(db, entities, *, as_of):
    from services.auth.service import execution_principal
    from services.workspaces.runtime import resolved_settings
    settings, principal = resolved_settings(db, allow_archived=True), execution_principal()
    financial = (any(item["id"] in principal.audiences and item["presentation"] == "investment" for item in settings["audiences"])
        and any(view["enabled"] and view["capability"] == "portfolio" for view in settings["views"]))
    current = list(db.scalars(select(Edge).where(Edge.kind.in_(("exposure", "holds") if financial else ("exposure",))).order_by(Edge.id).limit(1001)))
    if len(current) > 1000:
        return None, []
    relations = [row for item in current if active((row := at(item, as_of)), as_of)]
    fund = default_fund(db) if financial else None
    paths = []
    for edge in relations:
        if edge.kind != "exposure" or edge.src not in entities:
            continue
        source, instrument = at(db.get(Node, edge.src), as_of), at(db.get(Node, edge.dst), as_of)
        if source is None or instrument is None or instrument.kind != "instrument":
            continue
        ev = db.get(Evidence, edge.source_ev) if edge.source_ev else None
        if edge.source_ev and (ev is None or ev.available_at is None or ev.available_at > as_of or ev.created_at > as_of):
            continue
        ticker = (instrument.attrs or {}).get("ticker")
        if not isinstance(ticker, str) or not ticker.strip():
            continue
        held = [rel for rel in relations if rel.kind == "holds" and rel.src == fund and rel.dst == edge.dst]
        weight = holding(db, held[0], as_of) if len(held) == 1 else None
        paths.append({"entity": source.id, "instrument": instrument.id, "ticker": ticker.upper(),
            "direction": edge.attrs.get("direction"), "edge_type": edge.attrs.get("edge_type", "economic"),
            "held": True if weight is not None else None, "fund_weight": weight, "weight": None,
            "fund_weight_unit": "fraction" if weight is not None else None,
            "holding_source_ev": held[0].source_ev if weight is not None else None,
            "relation_id": edge.id, "relation_recorded_at": edge.recorded_at.isoformat(),
            "theses": [], "disclosed": edge.attrs.get("disclosed") is True,
            "path": f"{source.id} -[{edge.attrs.get('direction')}]-> {ticker.upper()}"})
    return ("holding" if any(path["held"] is True for path in paths) else "theme" if paths else None), paths


def require(db, insight, *, as_of=None):
    from db.types import canonical_json
    method = (insight.features or {}).get("exposure_method") or {}
    if not method and not insight.exposure_paths and (insight.features or {}).get("exposure") is None:
        return []
    identity = method.get("authority_evidence_id")
    receipt = db.get(Evidence, identity) if identity in (insight.evidence_ids or []) else None
    value = receipt.value if receipt is not None and isinstance(receipt.value, dict) else {}
    if (method.get("format") != "workspace-exposure/v1" or receipt is None
            or receipt.producer != "code:exposure-score/v1" or value.get("format") != method["format"]
            or canonical_json(value.get("paths")) != canonical_json(insight.exposure_paths)
            or value.get("exposure") != (insight.features or {}).get("exposure")
            or (as_of is not None and (receipt.available_at is None or receipt.available_at > as_of))):
        raise ValueError("original exposure scoring receipt unavailable")
    return insight.exposure_paths
