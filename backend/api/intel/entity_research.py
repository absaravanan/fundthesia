"""Research and explicitly configured panels for any Directory record."""
from collections import Counter
from datetime import timedelta
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from api.common import VISIBLE, cards, parse_as_of, sort_key
from db.base import SessionLocal
from db.data_models import Feature
from db.insight_models import Insight
from db.kg_models import Affiliation, ContributorScore, Node, RegisterChangelog
from services.auth import Principal, current_principal
from services.insights.products import signals
from services.insights.products.contracts import ledger
from services.kg import register
from services.kg.queries import exposure_paths
from services.workspaces.directory import resolve as directory_settings

router = APIRouter(prefix="/intel/entities", tags=["intel"])


def _kpis(db, entity_id: str, at, options) -> dict:
    out: dict[str, list] = {}
    if "metrics" not in options["sections"]:
        return out
    for f in db.execute(select(Feature).where(Feature.entity == entity_id, Feature.name.in_(options["metrics"]),
                                              Feature.available_at <= at).order_by(Feature.as_of)).scalars():
        out.setdefault(f.name, []).append({"as_of": f.as_of.isoformat(), "value": f.value, "unit": f.unit,
                                           "basis": (f.value_json or {}).get("basis", "estimate"),
                                           "source_ev": f.source_ev})
    return out


@router.get("/{entity_id}/research")
def research(entity_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        n = register.get_node(db, entity_id)
        if n is None or n.created_at > at:
            raise HTTPException(404, "entity not found")
        options = directory_settings(db, n)
        from services.evidence.access import require_current_sources
        from services.evidence.store import get as get_evidence
        from services.workspaces.entities import project
        relationships, source_ids = [], set()
        provenance_rows = db.scalars(select(RegisterChangelog).where(
            RegisterChangelog.recorded_at <= at, RegisterChangelog.outcome == "applied",
            RegisterChangelog.action.in_(("add_entity", "add_channel", "link_identity", "record_affiliation")),
            (RegisterChangelog.args["id"].astext == n.id) | (RegisterChangelog.args["node"].astext == n.id) |
            (RegisterChangelog.args["person"].astext == n.id) | (RegisterChangelog.args["org"].astext == n.id)
        ).order_by(RegisterChangelog.recorded_at.desc()).limit(200))
        for receipt in provenance_rows:
            for reference in receipt.evidence or []:
                identifier = reference.get("ev_id") if isinstance(reference, dict) else None
                if not identifier:
                    continue
                evidence = get_evidence(db, identifier)
                if evidence is None or evidence.available_at is None or evidence.available_at > at:
                    continue
                try:
                    require_current_sources(db, evidence)
                except HTTPException as exc:
                    if exc.status_code in (403, 404):
                        continue
                    raise
                source_ids.add(identifier)
        edges = {edge.id: edge for edge in [*register.edges_as_of(db, src=n.id, as_of=at),
            *register.edges_as_of(db, dst=n.id, as_of=at)]}
        for edge in edges.values():
            if edge.source_ev:
                evidence = get_evidence(db, edge.source_ev)
                if evidence is None or evidence.available_at is None or evidence.available_at > at:
                    continue
                try:
                    require_current_sources(db, evidence)
                except HTTPException as exc:
                    if exc.status_code in (403, 404):
                        continue
                    raise
                source_ids.add(edge.source_ev)
            other = db.get(Node, edge.dst if edge.src == n.id else edge.src)
            if other is not None and other.created_at <= at:
                relationships.append({'record_id': other.id, 'name': project(db, other, as_of=at)['name'],
                    'relationship': edge.kind, 'direction': 'outgoing' if edge.src == n.id else 'incoming',
                    'evidence_id': edge.source_ev})
        rows = db.execute(select(Insight).where(Insight.available_at > at - timedelta(weeks=12),
                                                Insight.available_at <= at, Insight.status.in_(VISIBLE))).scalars().all()
        rows = [r for r in rows if n.id in r.entities]
        for finding in rows:
            for identifier in finding.evidence_ids or []:
                evidence = get_evidence(db, identifier)
                if evidence is None or evidence.available_at is None or evidence.available_at > at:
                    continue
                try:
                    require_current_sources(db, evidence)
                except HTTPException as exc:
                    if exc.status_code in (403, 404):
                        continue
                    raise
                source_ids.add(identifier)
        weeks: dict[str, Counter] = {}
        for r in rows:
            wk = (r.available_at - timedelta(days=r.available_at.weekday())).date().isoformat()
            weeks.setdefault(wk, Counter())[r.type] += 1
        from services.kg.semantic import enabled as model_research_enabled
        model_contributors = model_research_enabled(db)
        contrib_query = select(ContributorScore).where(ContributorScore.lab_id == n.id,
                                                       ContributorScore.computed_at <= at)
        contrib_query = contrib_query.order_by(ContributorScore.person_id) if model_contributors else contrib_query.order_by(
            ContributorScore.key.desc(), ContributorScore.output_share.desc())
        contribs = list(db.scalars(contrib_query.limit(25))) if "contributors" in options["sections"] else []
        assessments = {}
        if "contributors" in options["sections"]:
            for receipt in db.scalars(select(RegisterChangelog).where(
                    RegisterChangelog.action == "contributor_assessment",
                    RegisterChangelog.outcome.in_(("applied", "pending")), RegisterChangelog.recorded_at <= at,
                    RegisterChangelog.args["lab"].astext == n.id
                    ).order_by(RegisterChangelog.recorded_at.desc(), RegisterChangelog.seq.desc())):
                args = receipt.args or {}
                assessments.setdefault(args.get("person"), {**(args.get("decision") or {}),
                    "outcome": receipt.outcome, "prompt_ref": receipt.prompt_ref, "model": receipt.model,
                    "recorded_at": receipt.recorded_at.isoformat(), "call_id": args.get("call_id")})
        if model_contributors:
            # IDs are operational display order, never the legacy weighted activity formula.
            ids = sorted({c.person_id for c in contribs} | {p for p in assessments if p})[:25]
            contribs = [SimpleNamespace(person_id=pid) for pid in ids]
        names = {x.id: x.name for x in db.scalars(select(Node).where(Node.id.in_(
            [c.person_id for c in contribs] or [""]))) }
        moves = db.execute(select(Affiliation).where(Affiliation.org_id == n.id, Affiliation.recorded_at <= at,
                                                     ((Affiliation.valid_from > at - timedelta(days=180)) |
                                                      (Affiliation.valid_to > at - timedelta(days=180))))).scalars().all() if "moves" in options["sections"] else []
        return {"id": n.id, "name": n.name, "tier": n.tier, "attrs": n.attrs,
                'relationships': relationships, 'source_evidence_ids': sorted(source_ids),
                "status": register.current_status(db, n.id, at),
                "timeline": [{"week": w, **c} for w, c in sorted(weeks.items())],
                "insights": cards(db, sorted(rows, key=sort_key)[:30]),
                "kpis": _kpis(db, n.id, at, options),
                "contributors": [{"person_id": c.person_id, "name": names.get(c.person_id, c.person_id),
                                  "key": (assessments.get(c.person_id, {}).get("outcome") == "applied" and assessments.get(c.person_id, {}).get("decision") == "follow") if model_contributors else c.key,
                                  "founder_or_lead": assessments.get(c.person_id, {}).get("founder_or_lead") if model_contributors else c.founder_or_lead,
                                  "card_contributor": assessments.get(c.person_id, {}).get("card_contributor") if model_contributors else c.card_contributor,
                                  "registered": c.person_id in names,
                                  "assessment": assessments.get(c.person_id),
                                  "assessment_pending": model_contributors and (c.person_id not in assessments or assessments[c.person_id].get("outcome") == "pending"),
                                  "output_share": None if model_contributors or c.person_id in assessments else c.output_share} for c in contribs] if "contributors" in options["sections"] else [],
                "moves": [{"person_id": a.person_id, "role": a.role,
                           "joined": a.valid_from.isoformat() if a.valid_from else None,
                           "left": a.valid_to.isoformat() if a.valid_to else None} for a in moves] if "moves" in options["sections"] else [],
                "contracts": ledger(db, as_of=at, lab_id=n.id) if "contracts" in options["sections"] else [],
                "tickers": exposure_paths(db, n.id, at) if "exposure" in options["sections"] else [],
                "talent": {"hiring": signals.hiring_signals(db, n.id, at), "attrition": signals.cohort_attrition(db, n.id, at)} if "talent" in options["sections"] else None,
                "identities": [{"platform": i.platform, "handle": i.handle, "confidence": i.confidence,
                                "anchor": i.anchor, "evidence": i.evidence}
                               for i in register.identities_as_of(db, n.id, at)] if "identities" in options["sections"] else [],
                "affiliations": [{"org": a.org_id, "role": a.role, "confidence": a.confidence,
                                  "from": a.valid_from.isoformat() if a.valid_from else None,
                                  "to": a.valid_to.isoformat() if a.valid_to else None}
                                 for a in db.scalars(select(Affiliation).where(Affiliation.person_id == n.id,
                                                                               Affiliation.recorded_at <= at))] if "affiliations" in options["sections"] else [],
                "sections": options["sections"]}


@router.get("/research/summary")
def summary(kind: str, as_of: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    """Collection panels are scoped to the explicitly selected record type."""
    from services.workspaces import entities
    from services.workspaces.settings import ResearchPanels
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        _, types = entities.definitions(db)
        definition = next((item for item in types if item["id"] == kind), None)
        if definition is None:
            raise HTTPException(404, "record type is not configured in Directory")
        options = ResearchPanels.model_validate(definition.get("research") or {})
        nodes = list(db.scalars(select(Node).where(Node.redirect_to.is_(None), Node.created_at <= at)))
        ids = {item["id"] for item in entities.project_many(db, nodes, as_of=at)
               if item["kind"] == kind and item["status"] != "retired"}
        contracts = [row for row in ledger(db, as_of=at) if row.get("lab") in ids] if "contracts" in options.sections else []
        matrix = signals.talent_matrix(db, at - timedelta(days=90), at) if "talent" in options.sections else {}
        return {"sections": options.sections, "contracts": contracts,
                "talent": [{"from": source, "to": target, "count": count} for source, targets in matrix.items()
                           if source in ids for target, count in targets.items() if target in ids]}
