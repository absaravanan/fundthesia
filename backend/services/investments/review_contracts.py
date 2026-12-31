"""Typed investment assumptions, decisions, and explicit review transitions."""
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract, FinancialDecimal

Identifier = Annotated[str, Field(min_length=1, max_length=200)]
ShortText = Annotated[str, Field(min_length=1, max_length=1000)]


class ResearchRevision(Contract):
    title: str = Field(min_length=3, max_length=200)
    fund_id: Identifier
    rationale: str = Field(min_length=20, max_length=10000)
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=50)
    review_due_at: AwareDatetime
    previous_id: Identifier | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)


class EventExpectation(Contract):
    entity_id: Identifier
    event_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,99}$")
    expected_status: Literal['announced', 'occurred', 'delayed', 'cancelled']
    not_after: AwareDatetime


class AssumptionRequest(ResearchRevision):
    thesis_id: Identifier
    statement: str = Field(min_length=10, max_length=5000)
    importance: Literal["critical", "high", "medium", "low"]
    invalidation: str = Field(min_length=10, max_length=5000)
    expectation_id: Identifier | None = None
    conviction: Literal["high", "medium", "low"] | None = None
    event_expectation: EventExpectation | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def one_expectation(self):
        if self.expectation_id and self.event_expectation:
            raise ValueError('Choose a financial expectation or an event expectation, not both')
        return self


class DecisionRequest(ResearchRevision):
    snapshot_id: Identifier
    instrument_id: Identifier | None = None
    thesis_id: Identifier | None = None
    action: Literal["initiate", "add", "trim", "hold", "exit", "hedge_review", "no_action"]
    proposed_weight: FinancialDecimal | None = Field(default=None, ge=-10, le=10)
    alternatives: list[ShortText] = Field(min_length=1, max_length=20)
    risks: list[ShortText] = Field(min_length=1, max_length=20)
    expected_outcome: str = Field(min_length=10, max_length=5000)


class ReviewerGrantRequest(Contract):
    user_id: Identifier
    enabled: bool
    expected_version: int = Field(ge=0)


class SubmissionSelection(Contract):
    kind: Literal["assumption", "decision"]
    revision_id: Identifier
    reviewer_id: Identifier
    target: Literal["reviewer", "workspace"] = "reviewer"


class SubmitRequest(SubmissionSelection):
    expected_preview_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consent_selected_content: Literal[True]
    consent_selected_evidence: Literal[True]
    idempotency_key: str = Field(min_length=8, max_length=200)


class ReviewOutcome(Contract):
    thesis_assessment: Literal["supported", "challenged", "unresolved"]
    process_assessment: Literal["sound", "needs_improvement", "unresolved"]
    price_outcome: str = Field(min_length=1, max_length=3000)
    lessons: str = Field(min_length=10, max_length=5000)


class ReviewEventRequest(Contract):
    action: Literal["approve", "return", "withdraw", "outcome_review"]
    rationale: str = Field(min_length=10, max_length=10000)
    outcome: ReviewOutcome | None = None
    expected_state: Literal["submitted", "approved", "returned", "withdrawn"]
    idempotency_key: str = Field(min_length=8, max_length=200)
