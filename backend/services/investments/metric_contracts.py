"""Financial observation and expectation contracts with explicit compatible dimensions."""
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import (
    CalculatedDecimal,
    Contract,
    Currency,
    DecimalValue,
    FinancialDecimal,
    MetricPeriod,
    PeriodKind,
    ValueUnit,
)


class MetricDefinitionRequest(Contract):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    name: str = Field(min_length=1, max_length=200)
    unit: ValueUnit
    period_kind: PeriodKind
    favorable_direction: Literal["higher", "lower", "uninterpreted"] = "uninterpreted"


class FinancialObservationRequest(Contract):
    entity_id: str = Field(min_length=1, max_length=200)
    metric_id: str = Field(min_length=1, max_length=64)
    value: DecimalValue
    scale: Literal["unit", "thousand", "million", "billion"] = "unit"
    period: MetricPeriod
    accounting_basis: str = Field(min_length=1, max_length=100)
    consolidation_scope: str = Field(min_length=1, max_length=100)
    evidence_id: str = Field(min_length=1, max_length=200)
    visibility: Literal["private", "workspace"] = "private"
    source_kind: Literal["reported", "management_guidance", "analyst_estimate", "consensus"]
    supersedes_id: str | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode="after")
    def scale_dimension(self):
        if self.value.unit in ("fraction", "percentage_points", "multiple") and self.scale != "unit":
            raise ValueError("Ratios, multiples, and percentage points cannot have a monetary scale")
        return self


class ExpectedRange(Contract):
    lower: FinancialDecimal
    upper: FinancialDecimal

    @model_validator(mode='after')
    def ordered(self):
        if self.lower > self.upper:
            raise ValueError('Expected range lower bound must not exceed its upper bound')
        return self


class ExpectationRequest(Contract):
    fund_id: str = Field(min_length=1, max_length=200)
    thesis_id: str | None = Field(default=None, max_length=200)
    entity_id: str = Field(min_length=1, max_length=200)
    metric_id: str = Field(min_length=1, max_length=64)
    value: DecimalValue
    expected_range: ExpectedRange | None = None
    period: MetricPeriod
    accounting_basis: str = Field(min_length=1, max_length=100)
    consolidation_scope: str = Field(min_length=1, max_length=100)
    rationale: str = Field(min_length=10, max_length=10000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    previous_id: str | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode='after')
    def point_in_range(self):
        if self.expected_range and not self.expected_range.lower <= self.value.value <= self.expected_range.upper:
            raise ValueError('The explicit point expectation must lie within the expected range')
        return self


class ComparisonFX(Contract):
    from_currency: Currency
    to_currency: Currency
    rate: FinancialDecimal = Field(gt=0)
    period: MetricPeriod
    rate_basis: Literal['period_average', 'period_end', 'analyst_selected']
    evidence_id: str = Field(min_length=1, max_length=200)
    rationale: str = Field(min_length=20, max_length=2000)


class FrozenComparisonFX(ComparisonFX):
    original_actual: FinancialDecimal
    source_available_at: AwareDatetime
    qualification: str


class ComparisonRequest(Contract):
    fx_conversion: ComparisonFX | None = Field(default=None, exclude_if=lambda value: value is None)
    observation_id: str = Field(min_length=1, max_length=200)
    expectation_id: str = Field(min_length=1, max_length=200)


class FindingComparisonRequest(ComparisonRequest):
    finding_id: str = Field(min_length=1, max_length=200)
    fund_id: str = Field(min_length=1, max_length=200)
    knowledge_cutoff: AwareDatetime


class ExpectationComparison(Contract):
    fx_conversion: FrozenComparisonFX | None = Field(default=None, exclude_if=lambda value: value is None)
    comparison_currency: Currency | None = Field(default=None, exclude_if=lambda value: value is None)
    id: str
    fund_id: str
    observation_id: str
    expectation_id: str
    compatible: bool
    incompatibilities: list[str]
    actual: CalculatedDecimal | None
    expected: CalculatedDecimal | None
    expected_range: ExpectedRange | None = None
    range_position: Literal['below', 'within', 'above'] | None = None
    absolute_delta: CalculatedDecimal | None
    relative_delta: CalculatedDecimal | None
    is_prior_expectation: bool
    interpretation: Literal["above", "below", "equal", "unavailable"]
    favorable: bool | None
    visibility: str
    sample_inputs: bool = False
    method: str = "actual_minus_expected_relative_to_absolute_expected"


class MetricDefinitionView(MetricDefinitionRequest):
    recorded_at: AwareDatetime


class FinancialInputView(Contract):
    id: str
    entity_id: str
    metric_id: str
    value: DecimalValue
    period: MetricPeriod
    accounting_basis: str
    consolidation_scope: str
    recorded_at: AwareDatetime
    visibility: Literal['private', 'workspace']
    owner_id: str | None
    is_current: bool | None = None
    successor_id: str | None = None
    knowledge_cutoff: AwareDatetime | None = None


class FinancialObservationView(FinancialInputView):
    evidence_id: str
    available_at: AwareDatetime
    source_kind: Literal['reported', 'management_guidance', 'analyst_estimate', 'consensus']
    source_scale: Literal['unit', 'thousand', 'million', 'billion']
    supersedes_id: str | None
    verification_status: Literal['analyst_entered']
    sample_inputs: bool


class ExpectationView(FinancialInputView):
    fund_id: str
    thesis_id: str | None
    rationale: str
    evidence_ids: list[str]
    previous_id: str | None
    expected_range: ExpectedRange | None = None


class FinancialPage(Contract):
    next_cursor: str | None
    knowledge_cutoff: AwareDatetime
    unavailable_count: int = Field(ge=0)


class FinancialObservationPage(FinancialPage):
    items: list[FinancialObservationView]


class ExpectationPage(FinancialPage):
    items: list[ExpectationView]


class ComparisonPage(FinancialPage):
    items: list[ExpectationComparison]
