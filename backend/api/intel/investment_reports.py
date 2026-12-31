"""Preview and save an explicit frozen selection for investment meeting reports."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.insight_models import Insight
from db.investment_assumption_models import AssumptionObservationCheck
from db.investment_models import PortfolioSnapshot
from db.investment_monitor_models import MonitorDefinition, MonitorOccurrence, ResearchReviewItem
from db.investment_review_models import InvestmentDecision, InvestmentSubmission, PublishedInvestmentReview
from db.types import now
from services.auth import Principal, current_principal
from services.investments import (
    access,
    economic,
    fund_relevance,
    monitoring,
    report_inputs,
    reports,
    reviews,
    workqueue,
)
from services.investments.report_contracts import InvestmentReportSelection, SaveInvestmentReport

router = APIRouter(prefix="/intel/investments/reports", tags=["investment reports"])


def mutate(fn, body, principal, as_of):
    access.live(as_of)
    with SessionLocal() as db:
        try:
            result = fn(db, body, principal)
            db.commit()
            return reviews.json_value(result)
        except IntegrityError as exc:
            raise HTTPException(409, "Report inputs changed concurrently; preview the selection again") from exc


@router.post("/preview")
def preview(body: InvestmentReportSelection, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(reports.preview, body, p, as_of)


@router.post("")
def save(body: SaveInvestmentReport, as_of: str | None = None, p: Principal = Depends(writer)):
    return mutate(reports.save, body, p, as_of)


@router.get("/options")
def options(fund_id: str, audience: str, knowledge_cutoff: datetime, visibility: Literal["private", "workspace"] = "private",
        snapshot_id: str | None = None, p: Principal = Depends(current_principal)):
    from services.workspaces.capabilities import require_path
    from services.workspaces.runtime import resolved_settings
    with SessionLocal() as db:
        require_path(resolved_settings(db, allow_archived=True), "/intel/reports")
        cutoff = parse_as_of(knowledge_cutoff.isoformat())
        if knowledge_cutoff.tzinfo is None:
            raise HTTPException(422, "The report cutoff requires an explicit timezone")
        if cutoff > now():
            raise HTTPException(422, "The report cutoff cannot be in the future")
        report_inputs.audience(db, p, audience)
        ctx = fund_relevance.context(db, fund_id, cutoff, snapshot_id=snapshot_id, shared=visibility == "workspace")
        shared = visibility == "workspace"
        query = select(Insight).where(Insight.created_at <= cutoff, Insight.available_at <= cutoff).order_by(Insight.available_at.desc()).limit(300)
        if shared:
            query = query.where(Insight.id.in_(report_inputs.shared_finding_ids()))
        latest, findings = {}, []
        for row in db.scalars(query):
            try:
                item = economic.finding(db, row.id, cutoff, shared=shared, include_retracted=True)
            except HTTPException as exc:
                if exc.status_code in (404, 422):
                    continue
                raise
            if item.story_id not in latest or item.revision > latest[item.story_id].revision:
                latest[item.story_id] = item
        for item in latest.values():
            if item.status == "retracted":
                continue
            relevance = fund_relevance.compute(db, item.id, ctx)
            findings.append({"id": item.id, "title": item.claim, "priority": relevance["review_priority"], "status": item.status})
            if len(findings) == 100:
                break
        publications = list(db.scalars(select(PublishedInvestmentReview).where(PublishedInvestmentReview.fund_id == fund_id,
            PublishedInvestmentReview.published_at <= cutoff).order_by(PublishedInvestmentReview.published_at.desc()).limit(200)))
        original_decisions = list(db.scalars(select(InvestmentDecision).where(InvestmentDecision.fund_id == fund_id,
            InvestmentDecision.recorded_at <= cutoff).order_by(InvestmentDecision.recorded_at.desc()).limit(100))) if not shared else []
        from services.investments.assumption_checks import view as check_view
        from services.investments.report_retention import visible
        def check_choice(row):
            check_view(db, row, cutoff, include_review_item=False)
            return {"id": row.id, "title": row.result["assumption_title"] + " · " + row.result["proposed_effect"], "assumption_id": row.published_assumption_id}
        def private_decision_choice(row):
            reviews.require_revision_sources(db, row)
            return {"id": row.id, "title": row.title}
        private_decisions = visible(original_decisions, private_decision_choice)
        selections = list(db.scalars(select(InvestmentSubmission).where(InvestmentSubmission.fund_id == fund_id,
            InvestmentSubmission.decision_id.is_not(None), InvestmentSubmission.recorded_at <= cutoff)
            .order_by(InvestmentSubmission.recorded_at.desc()).limit(100))) if not shared else []
        check_query = select(AssumptionObservationCheck).where(AssumptionObservationCheck.fund_id == fund_id, AssumptionObservationCheck.recorded_at <= cutoff)
        review_query = select(ResearchReviewItem).where(ResearchReviewItem.fund_id == fund_id, ResearchReviewItem.recorded_at <= cutoff)
        occurrence_query = select(MonitorOccurrence, MonitorDefinition.title).join(MonitorDefinition, MonitorOccurrence.monitor_id == MonitorDefinition.id).where(
            MonitorDefinition.fund_id == fund_id, MonitorOccurrence.recorded_at <= cutoff)
        if shared:
            check_query = check_query.where(AssumptionObservationCheck.visibility == "workspace")
            review_query = review_query.where(ResearchReviewItem.visibility == "workspace")
            occurrence_query = occurrence_query.where(MonitorOccurrence.visibility == "workspace")
        snapshots = db.scalars(select(PortfolioSnapshot).where(PortfolioSnapshot.fund_id == fund_id, PortfolioSnapshot.effective_at <= cutoff,
            PortfolioSnapshot.recorded_at <= cutoff).order_by(PortfolioSnapshot.effective_at.desc(), PortfolioSnapshot.recorded_at.desc()).limit(25))
        from services.investments.report_model_inputs import choices as model_choices
        from services.investments.report_performance import choices as performance_choices
        return reviews.json_value({**model_choices(db, fund_id, cutoff, shared=shared), "performance_records": performance_choices(db, fund_id, cutoff), "fund_id": fund_id, "snapshot_id": ctx["snapshot"].id if ctx["snapshot"] else None,
            "snapshots": [{"id": row.id, "title": f"{row.source_name} · {row.effective_at.isoformat()} · {row.scope}", "sample": row.sample} for row in snapshots],
            "findings": findings, "assumptions": [{"id": row.id, "title": row.payload["title"]} for row in publications if row.kind == "assumption"],
            "decisions": [{"id": row.id, "title": row.payload["title"]} for row in publications if row.kind == "decision"],
            "private_decisions": private_decisions,
            "approved_selections": [{"id": row.id, "title": row.payload["title"]} for row in selections if reviews.state(db, row, cutoff) == "approved"],
            "observation_checks": visible(db.scalars(check_query.order_by(AssumptionObservationCheck.recorded_at.desc()).limit(100)), check_choice),
            "reviews": visible(db.scalars(review_query.order_by(ResearchReviewItem.recorded_at.desc()).limit(100)), lambda row: workqueue.project(db, row, cutoff)),
            "occurrences": visible(db.execute(occurrence_query.order_by(MonitorOccurrence.recorded_at.desc()).limit(100)),
                lambda entry: {"id": monitoring.occurrence_view(db, entry[0], cutoff, include_history=False)['id'], "title": entry[1]}),
            "limitations": ["Choices are bounded to recent permitted records; this is not a complete coverage inventory.", "Selected model runs and provider-performance records retain their own dated inputs and coverage. Exact provider valuation-date windows are required; separate records are not averaged or combined."]})
