"""One point-in-time projection for thesis list and detail investment reviews."""
from fastapi import HTTPException
from sqlalchemy import and_, func, select

from db.investment_relevance_models import EconomicRelationship, FundFindingAssessment
from db.investment_review_models import PublishedInvestmentReview
from db.kg_models import Node
from services.investments import conditions, economic


def latest_publications(db, cutoff, *, fund_id=None):
    versions = select(PublishedInvestmentReview.id, PublishedInvestmentReview.workspace_id,
        func.row_number().over(partition_by=(PublishedInvestmentReview.workspace_id, PublishedInvestmentReview.record_id),
            order_by=(PublishedInvestmentReview.published_at.desc(), PublishedInvestmentReview.id.desc())).label("version"))
    versions = versions.where(PublishedInvestmentReview.kind == "assumption", PublishedInvestmentReview.published_at <= cutoff)
    if fund_id:
        versions = versions.where(PublishedInvestmentReview.fund_id == fund_id)
    latest = versions.subquery()
    query = select(PublishedInvestmentReview).join(latest, and_(PublishedInvestmentReview.id == latest.c.id,
        PublishedInvestmentReview.workspace_id == latest.c.workspace_id)).where(latest.c.version == 1)
    rows = list(db.scalars(query.order_by(PublishedInvestmentReview.published_at.desc(), PublishedInvestmentReview.id.desc()).limit(2001)))
    if len(rows) > 2000:
        raise HTTPException(422, "Current assumptions exceed this review limit; select a fund to narrow the review")
    return rows


def projection(db, cutoff, *, fund_id=None, thesis_id=None, include_private=False):
    if fund_id:
        from services.investments import access
        access.node(db, fund_id, "fund")
    publications = latest_publications(db, cutoff, fund_id=fund_id)
    if thesis_id:
        publications = [row for row in publications if row.payload.get("thesis_id") == thesis_id]
    identifiers = [row.id for row in publications]
    replaced = select(FundFindingAssessment.previous_id).where(FundFindingAssessment.previous_id.is_not(None), FundFindingAssessment.recorded_at <= cutoff)
    query = select(FundFindingAssessment).where(FundFindingAssessment.published_assumption_id.in_(identifiers),
        FundFindingAssessment.recorded_at <= cutoff, FundFindingAssessment.id.not_in(replaced))
    if not include_private:
        replaced = replaced.where(FundFindingAssessment.visibility == "workspace")
        query = select(FundFindingAssessment).where(FundFindingAssessment.published_assumption_id.in_(identifiers),
            FundFindingAssessment.recorded_at <= cutoff, FundFindingAssessment.id.not_in(replaced), FundFindingAssessment.visibility == "workspace")
    assessments = list(db.scalars(query.order_by(FundFindingAssessment.recorded_at.desc(), FundFindingAssessment.id.desc()).limit(2001))) if identifiers else []
    if len(assessments) > 2000:
        raise HTTPException(422, "Assessment history exceeds this review limit; select a fund or thesis")
    by_assumption = {}
    for assessment in assessments:
        data = assessment.assessment
        sources = [conditions.source(db, identifier, cutoff, 36500, shared=not include_private) for identifier in assessment.evidence_ids]
        eligible = bool(sources) and all(source is not None for source in sources)
        if assessment.relationship_id:
            relation = db.get(EconomicRelationship, assessment.relationship_id)
            current = db.scalar(select(EconomicRelationship.id).where(EconomicRelationship.record_id == relation.record_id,
                EconomicRelationship.recorded_at <= cutoff, EconomicRelationship.valid_from <= cutoff)
                .order_by(EconomicRelationship.recorded_at.desc(), EconomicRelationship.id.desc()).limit(1)) if relation else None
            eligible = bool(eligible and relation and relation.recorded_at <= cutoff and relation.valid_from <= cutoff and (
                relation.valid_to is None or relation.valid_to > cutoff) and current == relation.id and all(
                    conditions.source(db, identifier, cutoff, 36500, shared=not include_private) for identifier in relation.evidence_ids))
        try:
            finding = economic.finding(db, assessment.finding_id, cutoff, shared=not include_private)
        except HTTPException as exc:
            if exc.status_code not in (404, 422):
                raise
            finding, eligible = None, False
        by_assumption.setdefault(assessment.published_assumption_id, []).append({
            "id": assessment.id, "finding_id": assessment.finding_id if finding else None,
            "finding_claim": finding.claim if finding else "Source finding is unavailable at this cutoff",
            "effect": data["effect"], "material_invalidation": data["material_invalidation"],
            "rationale": data["rationale"], "owner_id": assessment.owner_id, "visibility": assessment.visibility,
            "recorded_at": assessment.recorded_at, "source_eligible": eligible,
            "evidence_ids": assessment.evidence_ids if eligible else [],
            "sample_inputs": any(source and source["sample_inputs"] for source in sources),
        })
    rows = []
    for publication in publications:
        data = publication.payload
        impacts = by_assumption.get(publication.id, [])
        impacts.sort(key=lambda row: (not row["source_eligible"], not row["material_invalidation"], row["effect"] != "challenging"))
        eligible = [row for row in impacts if row["source_eligible"]]
        fund = db.get(Node, publication.fund_id)
        from services.workflow.clock import parse_dt
        due = parse_dt(data.get("review_due_at"))
        rows.append({"id": publication.id, "record_id": publication.record_id, "fund_id": publication.fund_id,
            "fund_name": fund.name if fund else publication.fund_id, "thesis_id": data.get("thesis_id"),
            "title": data["title"], "statement": data.get("statement"), "invalidation": data.get("invalidation"), "importance": data.get("importance"),
            "conviction": data.get("conviction"), "review_due_at": due, "overdue": bool(due and due < cutoff),
            "authored_by": publication.authored_by, "approved_by": publication.approved_by, "published_at": publication.published_at,
            "challenged": any(row["effect"] == "challenging" for row in eligible),
            "material_challenge": any(row["effect"] == "challenging" and row["material_invalidation"] for row in eligible),
            "unresolved": any(row["effect"] == "unresolved" for row in eligible),
            "unavailable_assessments": any(not row["source_eligible"] for row in impacts),
            "sample_inputs": bool(data.get("sample_inputs") or any(row["sample_inputs"] for row in impacts)),
            "expectation": data.get("expectation"), "event_expectation": data.get("event_expectation"), "assessments": impacts})
    rows.sort(key=lambda row: (not row["material_challenge"], not row["challenged"], not row["overdue"], row["title"], row["fund_id"]))
    return {"knowledge_cutoff": cutoff, "scope": "personal_included" if include_private else "shared",
        "assumptions": rows, "funds": summaries(rows)}


def summaries(rows):
    funds = {}
    for row in rows:
        fund = funds.setdefault(row["fund_id"], {"fund_id": row["fund_id"], "fund_name": row["fund_name"],
            "assumptions": 0, "challenged": 0, "material_challenges": 0, "overdue": 0, "unavailable_assessments": 0})
        fund["assumptions"] += 1
        fund["challenged"] += int(row["challenged"])
        fund["material_challenges"] += int(row["material_challenge"])
        fund["overdue"] += int(row["overdue"])
        fund["unavailable_assessments"] += int(row["unavailable_assessments"])
    return sorted(funds.values(), key=lambda row: (-row["material_challenges"], -row["challenged"], row["fund_name"]))


def for_thesis(projection, thesis_id, *, details=False):
    rows = [row for row in projection["assumptions"] if row["thesis_id"] == thesis_id]
    return {"scope": projection["scope"], "knowledge_cutoff": projection["knowledge_cutoff"], "funds": summaries(rows),
        **({"assumptions": rows} if details else {})}
