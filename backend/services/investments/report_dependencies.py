"""Report freshness is a read-time annotation; saved text and inputs never change."""
from fastapi import HTTPException
from sqlalchemy import select

from db.insight_models import Insight
from db.investment_assumption_models import AssumptionObservationCheck
from db.investment_models import PortfolioSnapshot
from db.investment_monitor_models import MonitorOccurrence, ResearchReviewItem
from db.investment_relevance_models import EconomicRelationship, FundFindingAssessment, FundRelevancePolicy
from db.investment_review_models import InvestmentDecision, InvestmentSubmission, PublishedInvestmentReview
from db.platform_models import SourceItem
from db.types import sha256
from services.investments import assumption_checks, conditions, economic, monitoring, reviews, workqueue


def status(db, inputs, dependencies, cutoff, *, shared):
    warnings = []
    model_inputs_superseded = False

    def warn(kind, identifier, message):
        warnings.append({"kind": kind, "input_id": identifier, "message": message})

    for dependency in dependencies:
        kind, identifier = dependency["kind"], dependency["id"]
        if kind == 'performance_record':
            from services.investments.report_performance import status as performance_status
            performance_review = performance_status(db, dependency, cutoff)
            warnings.extend(performance_review['warnings'])
            model_inputs_superseded = model_inputs_superseded or performance_review['contains_superseded_inputs']
        elif kind in ('valuation_run', 'scenario_run'):
            from services.investments.report_model_inputs import status as model_status
            model_review = model_status(db, dependency, cutoff, shared=shared)
            warnings.extend(model_review['warnings'])
            model_inputs_superseded = model_inputs_superseded or model_review['contains_superseded_inputs']
        elif kind == "finding":
            query = select(Insight).where(Insight.story_id == dependency["story_id"], Insight.created_at <= cutoff, Insight.available_at <= cutoff)
            if shared:
                from services.investments.report_inputs import shared_finding_ids
                query = query.where(Insight.id.in_(shared_finding_ids()))
            rows = list(db.scalars(query.order_by(Insight.revision.desc()).limit(101)))
            eligible = []
            for row in rows:
                try:
                    eligible.append(economic.finding(db, row.id, cutoff, shared=shared, include_retracted=True))
                except HTTPException as exc:
                    if exc.status_code in (404, 422):
                        continue
                    raise
            latest = max(eligible, key=lambda row: row.revision) if eligible else None
            if latest is None:
                warn("finding_unavailable", identifier, "A selected finding is unavailable at this review cutoff.")
            elif latest.status == "retracted":
                warn("finding_retracted", identifier, "A selected finding has been retracted. Its original report text is retained.")
            elif latest.id != identifier or latest.revision > dependency["revision"]:
                warn("finding_superseded", identifier, "A newer finding revision is available; this report contains the selected earlier revision.")
            elif sha256(latest.__dict__) != dependency["digest"]:
                warn("finding_changed", identifier, "The retained finding record has changed since capture; the report preserves its original representation.")
        elif kind == "publication":
            latest = db.scalar(select(PublishedInvestmentReview.id).where(PublishedInvestmentReview.record_id == dependency["record_id"],
                PublishedInvestmentReview.kind == dependency["research_kind"], PublishedInvestmentReview.published_at <= cutoff)
                .order_by(PublishedInvestmentReview.published_at.desc(), PublishedInvestmentReview.id.desc()).limit(1))
            if latest and latest != identifier:
                warn("approved_revision_superseded", identifier, "A selected approved assumption or decision has a newer approved revision.")
        elif kind == "private_decision":
            if db.scalar(select(InvestmentDecision.id).where(InvestmentDecision.previous_id == identifier, InvestmentDecision.recorded_at <= cutoff).limit(1)):
                warn("private_decision_superseded", identifier, "The selected private decision has a newer revision.")
        elif kind == "approved_selection":
            row = db.get(InvestmentSubmission, identifier)
            if row is None or [event.id for event in reviews.events(db, identifier, cutoff)] != dependency["event_ids"]:
                warn("selection_review_changed", identifier, "The selected participant review has a later review event or is unavailable.")
        elif kind == "review_item":
            row = db.get(ResearchReviewItem, identifier)
            if row is None or workqueue.project(db, row, cutoff)["revision"] != dependency["revision"]:
                warn("review_state_changed", identifier, "A selected accountable review has changed since the report cutoff.")
        elif kind == "occurrence":
            row = db.get(MonitorOccurrence, identifier)
            if row is None or [event["id"] for event in monitoring.occurrence_view(db, row, cutoff)["history"]] != dependency["history_ids"]:
                warn("occurrence_review_changed", identifier, "A selected occurrence has a later human review or is unavailable.")
        elif kind == "observation_check":
            row = db.get(AssumptionObservationCheck, identifier)
            if row is None:
                warn("observation_check_unavailable", identifier, "A selected financial observation check is unavailable.")
            elif assumption_checks.view(db, row, cutoff, include_review_item=False)["newer_inputs_recorded"]:
                warn("observation_inputs_changed", identifier, "Newer eligible observations were recorded after a selected financial check.")
        elif kind in ("relationship", "assessment"):
            model = EconomicRelationship if kind == "relationship" else FundFindingAssessment
            query = select(model.id).where(model.previous_id == identifier, model.recorded_at <= cutoff)
            if kind == "relationship":
                query = query.where(EconomicRelationship.valid_from <= cutoff)
            if shared:
                query = query.where(model.visibility == "workspace")
            if db.scalar(query.limit(1)):
                warn(kind + "_superseded", identifier, "An economic mechanism or attributable assessment used in relevance has a newer revision.")
        elif kind == "policy":
            latest = db.scalar(select(FundRelevancePolicy.id).where(FundRelevancePolicy.fund_id == inputs["fund"]["id"], FundRelevancePolicy.recorded_at <= cutoff)
                .order_by(FundRelevancePolicy.recorded_at.desc()).limit(1))
            if (latest or "baseline") != identifier:
                warn("relevance_policy_changed", identifier, "Fund review rules have a newer revision; the report keeps the original rules.")
        elif kind == "evidence":
            if conditions.source(db, identifier, cutoff, 36500, shared=shared) is None:
                warn("source_unavailable", identifier, "A selected evidence lineage is no longer eligible at this review cutoff.")
        elif kind == "source":
            if conditions.source(db, identifier, cutoff, 36500, shared=shared) is None:
                warn("source_unavailable", identifier, "A selected source is no longer eligible; its frozen quotation remains labeled as captured research.")
            current = db.get(SourceItem, dependency["item_id"])
            if current and current.updated_at <= cutoff and current.content_hash != dependency["content_hash"]:
                warn("source_updated", identifier, "A selected source has changed since the quoted representation was captured.")
        elif kind == "snapshot":
            row = db.get(PortfolioSnapshot, identifier)
            newer = db.scalar(select(PortfolioSnapshot.id).where(PortfolioSnapshot.fund_id == inputs["fund"]["id"],
                PortfolioSnapshot.recorded_at <= cutoff, PortfolioSnapshot.effective_at <= cutoff)
                .order_by(PortfolioSnapshot.effective_at.desc(), PortfolioSnapshot.recorded_at.desc()).limit(1))
            if row and newer and newer != identifier:
                warn("newer_holdings_available", identifier, "A later eligible holdings snapshot is available; this report retains its explicitly selected snapshot.")
    warnings = list({sha256(row): row for row in warnings}.values())
    return {"as_of": cutoff, "contains_superseded_inputs": model_inputs_superseded or any(row["kind"] in (
        "finding_retracted", "finding_superseded", "finding_changed", "approved_revision_superseded", "private_decision_superseded",
        "relationship_superseded", "assessment_superseded") for row in warnings), "warnings": warnings}
