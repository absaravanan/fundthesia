"""Human-reported workflow measurements; missing values are never zeros."""
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract, FinancialDecimal
from services.investments.review_contracts import Identifier


class RegisterWorkflowProtocol(Contract):
    title: str = Field(min_length=5, max_length=160)
    fund_id: Identifier
    evaluator_id: Identifier
    visibility: Literal['private', 'workspace'] = 'private'
    mode: Literal['prospective', 'retrospective'] = 'prospective'
    baseline_start: AwareDatetime
    baseline_end: AwareDatetime
    pilot_start: AwareDatetime
    pilot_end: AwareDatetime
    methodology: str = Field(min_length=30, max_length=4000)
    include_samples: bool = False
    idempotency_key: str = Field(min_length=8, max_length=100)

    @model_validator(mode='after')
    def windows(self):
        if not self.baseline_start < self.baseline_end <= self.pilot_start < self.pilot_end:
            raise ValueError('Choose ordered non-overlapping baseline and pilot windows')
        return self


class AgreeWorkflowProtocol(Contract):
    statement: str = Field(min_length=30, max_length=3000)


class RecordWorkflowObservation(Contract):
    previous_id: Identifier | None = None
    phase: Literal['baseline', 'pilot']
    task_kind: Literal['research_review', 'report_preparation', 'monitor_review', 'workflow_session']
    session_key: str = Field(min_length=1, max_length=100)
    occurred_at: AwareDatetime
    duration_seconds: FinancialDecimal | None = Field(default=None, ge=0, le=86400)
    eligible_developments: int | None = Field(default=None, ge=0, le=100000)
    material_misses: int | None = Field(default=None, ge=0, le=100000)
    alerts_reviewed: int | None = Field(default=None, ge=0, le=100000)
    false_positives: int | None = Field(default=None, ge=0, le=100000)
    participant_key: str | None = Field(default=None, min_length=1, max_length=100)
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=20)
    rationale: str = Field(min_length=10, max_length=3000)
    sample: bool = False
    idempotency_key: str = Field(min_length=8, max_length=100)

    @model_validator(mode='after')
    def dimensions(self):
        for numerator, denominator in ((self.material_misses, self.eligible_developments), (self.false_positives, self.alerts_reviewed)):
            if numerator is not None and (denominator is None or numerator > denominator):
                raise ValueError('A reported count needs a denominator at least as large')
        if self.task_kind != 'research_review' and (self.eligible_developments is not None or self.material_misses is not None):
            raise ValueError('Development counts belong to research reviews')
        if self.task_kind != 'monitor_review' and (self.alerts_reviewed is not None or self.false_positives is not None):
            raise ValueError('Alert counts belong to monitor reviews')
        if self.task_kind == 'workflow_session' and not self.participant_key:
            raise ValueError('A session needs a stable pseudonymous participant key')
        if self.task_kind != 'workflow_session' and self.participant_key:
            raise ValueError('Participant keys belong to session observations')
        return self
