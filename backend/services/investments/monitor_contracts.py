"""Bounded condition trees for investment monitoring; no executable expressions."""
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract, Currency, DecimalValue, FinancialDecimal, MetricPeriod
from services.investments.review_contracts import Identifier

CompareOperator = Literal["lt", "lte", "gt", "gte", "eq", "ne"]
SourceKind = Literal["reported", "management_guidance", "analyst_estimate", "consensus"]


class MetricSelector(Contract):
    entity_id: Identifier
    metric_id: Identifier
    period: MetricPeriod
    accounting_basis: str = Field(min_length=1, max_length=100)
    consolidation_scope: str = Field(min_length=1, max_length=100)
    currency: Currency | None = None
    source_kind: SourceKind = "reported"


class NumericCondition(Contract):
    operator: CompareOperator
    threshold: DecimalValue
    rearm_delta: FinancialDecimal = Field(default=Decimal("0"), ge=0)

    @model_validator(mode="after")
    def hysteresis_operator(self):
        if self.rearm_delta and self.operator in ("eq", "ne"):
            raise ValueError("Equality conditions do not support a rearm margin")
        return self


class ThresholdCondition(NumericCondition):
    kind: Literal["metric_threshold"]
    metric: MetricSelector


class ChangeCondition(NumericCondition):
    kind: Literal["metric_change"]
    metric: MetricSelector
    baseline_period: MetricPeriod
    change_basis: Literal["absolute", "relative"]

    @model_validator(mode="after")
    def ordered_periods(self):
        if self.baseline_period.end >= self.metric.period.start:
            raise ValueError("The baseline period must end before the comparison period starts")
        if self.baseline_period.kind != self.metric.period.kind:
            raise ValueError("Change conditions require matching period kinds")
        if self.change_basis == "relative" and self.threshold.unit != "fraction":
            raise ValueError("A relative change threshold must be a fraction")
        return self


class EventCondition(Contract):
    kind: Literal["dated_event"]
    entity_id: Identifier
    event_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,99}$")
    expected_status: Literal["announced", "occurred", "delayed", "cancelled"]
    not_after: AwareDatetime | None = None


class ThesisCondition(Contract):
    kind: Literal["thesis_condition"]
    published_assumption_id: Identifier
    operator: CompareOperator
    rearm_delta: FinancialDecimal = Field(default=Decimal("0"), ge=0)


AtomicCondition = Annotated[ThresholdCondition | ChangeCondition | EventCondition | ThesisCondition, Field(discriminator="kind")]


class GroupCondition(Contract):
    kind: Literal["all", "any"]
    conditions: list[AtomicCondition] = Field(min_length=2, max_length=10)


Condition = Annotated[ThresholdCondition | ChangeCondition | EventCondition | ThesisCondition | GroupCondition, Field(discriminator="kind")]


class MonitorRequest(Contract):
    title: str = Field(min_length=3, max_length=200)
    fund_id: Identifier
    assignee_id: Identifier
    condition: Condition
    visibility: Literal["private", "workspace"] = "private"
    due_at: AwareDatetime | None = None
    max_source_age_days: int = Field(default=120, ge=1, le=3650)
    cadence_minutes: int = Field(default=60, ge=2, le=1440)
    priority: Literal["critical", "high", "medium", "low"] = "medium"
    follow_up_days: int = Field(default=2, ge=1, le=30)
    previous_id: Identifier | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)


class MonitorLifecycleRequest(Contract):
    action: Literal["pause", "resume", "archive", "rearm"]
    rationale: str = Field(min_length=10, max_length=2000)
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: str = Field(min_length=8, max_length=200)


class EvaluateMonitorRequest(Contract):
    idempotency_key: str = Field(min_length=8, max_length=200)


class OccurrenceReviewRequest(Contract):
    action: Literal["confirm", "dismiss"]
    rationale: str = Field(min_length=10, max_length=5000)
    expected_state: Literal["proposed", "confirmed", "dismissed"]
    idempotency_key: str = Field(min_length=8, max_length=200)


class EventObservationRequest(Contract):
    entity_id: Identifier
    event_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,99}$")
    event_status: Literal["announced", "occurred", "delayed", "cancelled"]
    effective_at: AwareDatetime
    evidence_id: Identifier
    visibility: Literal["private", "workspace"] = "private"
    supersedes_id: Identifier | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)


class ReviewItemRequest(Contract):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=10000)
    fund_id: Identifier
    assignee_id: Identifier
    due_at: AwareDatetime
    priority: Literal["critical", "high", "medium", "low"]
    visibility: Literal["private", "workspace"] = "private"
    finding_id: Identifier | None = None
    published_review_id: Identifier | None = None
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=50)
    idempotency_key: str = Field(min_length=8, max_length=200)


class ReviewItemEventRequest(Contract):
    action: Literal["assign", "reschedule", "set_priority", "resolve", "reopen"]
    rationale: str = Field(min_length=10, max_length=5000)
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    assignee_id: Identifier | None = None
    due_at: AwareDatetime | None = None
    priority: Literal["critical", "high", "medium", "low"] | None = None
    resolution: Literal["published_decision", "approved_submission", "follow_up", "no_action"] | None = None
    resolution_id: Identifier | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode="after")
    def transition_fields(self):
        required = {"assign": self.assignee_id, "reschedule": self.due_at, "set_priority": self.priority,
                    "resolve": self.resolution, "reopen": True}[self.action]
        if required is None:
            raise ValueError(f"{self.action} requires its corresponding transition value")
        if self.action == "resolve" and self.resolution != "no_action" and not self.resolution_id:
            raise ValueError("A decision or follow-up resolution requires a linked record")
        allowed = {"assign": {"assignee_id"}, "reschedule": {"due_at"}, "set_priority": {"priority"},
                   "resolve": {"resolution", "resolution_id"}, "reopen": set()}[self.action]
        for key in ("assignee_id", "due_at", "priority", "resolution", "resolution_id"):
            if key not in allowed and getattr(self, key) is not None:
                raise ValueError(f"{key} does not belong to this transition")
        return self


class LegacyFollowUpAssignment(Contract):
    fund_id: Identifier
    assignee_id: Identifier
    due_at: AwareDatetime
    priority: Literal['critical', 'high', 'medium', 'low'] = 'medium'
    visibility: Literal['private', 'workspace'] = 'private'
    rationale: str = Field(min_length=20, max_length=5000)
    expected_source_revision: str = Field(pattern=r'^[0-9a-f]{64}$')
    idempotency_key: str = Field(min_length=8, max_length=200)
