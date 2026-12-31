from datetime import date
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract
from services.investments.review_contracts import Identifier


class ReportAction(Contract):
    finding_id: Identifier
    kind: Literal["review_item", "approved_decision", "private_decision", "approved_selection"]
    record_id: Identifier
    rationale: str = Field(min_length=20, max_length=2000)


class ReportPerformanceWindow(Contract):
    record_id: Identifier
    start: date
    end: date

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.end <= self.start:
            raise ValueError("Performance end valuation date must follow its start")
        return self


class InvestmentReportSelection(Contract):
    title: str = Field(min_length=3, max_length=200)
    fund_id: Identifier
    snapshot_id: Identifier
    audience: Identifier
    period_start: AwareDatetime
    knowledge_cutoff: AwareDatetime
    visibility: Literal["private", "workspace"] = "private"
    finding_ids: list[Identifier] = Field(default_factory=list, max_length=50)
    assumption_ids: list[Identifier] = Field(default_factory=list, max_length=50)
    decision_ids: list[Identifier] = Field(default_factory=list, max_length=50)
    private_decision_ids: list[Identifier] = Field(default_factory=list, max_length=25)
    approved_selection_ids: list[Identifier] = Field(default_factory=list, max_length=25)
    observation_check_ids: list[Identifier] = Field(default_factory=list, max_length=50)
    review_item_ids: list[Identifier] = Field(default_factory=list, max_length=100)
    occurrence_ids: list[Identifier] = Field(default_factory=list, max_length=50)
    valuation_run_ids: list[Identifier] = Field(default_factory=list, max_length=10)
    scenario_run_ids: list[Identifier] = Field(default_factory=list, max_length=10)
    performance_record_ids: list[Identifier] = Field(default_factory=list, max_length=10)
    performance_windows: list[ReportPerformanceWindow] = Field(default_factory=list, max_length=10)
    actions: list[ReportAction] = Field(default_factory=list, max_length=50)
    previous_report_id: Identifier | None = None

    @model_validator(mode="after")
    def bounded_selection(self):
        if self.period_start > self.knowledge_cutoff:
            raise ValueError("The reporting period must start on or before its knowledge cutoff")
        for name in ("finding_ids", "assumption_ids", "decision_ids", "private_decision_ids", "approved_selection_ids", "observation_check_ids", "review_item_ids", "occurrence_ids", "valuation_run_ids", "scenario_run_ids", "performance_record_ids"):
            values = getattr(self, name)
            if len(set(values)) != len(values):
                raise ValueError(f"Select distinct {name}")
        if len({window.record_id for window in self.performance_windows}) != len(self.performance_windows) or not {window.record_id for window in self.performance_windows} <= set(self.performance_record_ids):
            raise ValueError("Choose at most one explicit window for each selected performance record")
        if len({action.finding_id for action in self.actions}) != len(self.actions):
            raise ValueError("Choose one accountable action per selected finding")
        if not {action.finding_id for action in self.actions} <= set(self.finding_ids):
            raise ValueError("Action links must refer to selected findings")
        if self.visibility == "workspace" and (self.private_decision_ids or self.approved_selection_ids):
            raise ValueError("Private drafts and participant-only review selections cannot enter a workspace report")
        return self


class SaveInvestmentReport(InvestmentReportSelection):
    expected_preview_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consent_shared_selection: bool = False
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode="after")
    def explicit_share(self):
        if self.visibility == "workspace" and not self.consent_shared_selection:
            raise ValueError("Saving a workspace report requires explicit consent for this selected content")
        return self
