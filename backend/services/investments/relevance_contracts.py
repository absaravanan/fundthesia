"""Explicit economic mechanisms and attributable fund-specific research judgments."""
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract, FinancialDecimal, ValueUnit
from services.investments.review_contracts import Identifier

Direction = Literal["positive", "negative", "neutral", "mixed", "unknown"]


class SensitivityRange(Contract):
    low: FinancialDecimal
    high: FinancialDecimal
    numerator_unit: ValueUnit
    denominator_unit: ValueUnit
    method: str = Field(min_length=10, max_length=2000)

    @model_validator(mode="after")
    def ordered(self):
        if self.low > self.high:
            raise ValueError("Sensitivity range lower bound exceeds its upper bound")
        if self.numerator_unit in ("currency", "currency_per_share") or self.denominator_unit in ("currency", "currency_per_share"):
            raise ValueError("Monetary sensitivity requires a currency-aware provider model; use qualitative relationships here")
        return self


class EconomicRelationshipRequest(Contract):
    subject_id: Identifier
    instrument_id: Identifier
    driver: str = Field(min_length=3, max_length=300)
    mechanism: str = Field(min_length=20, max_length=5000)
    channel: Literal["revenue", "cost", "capital"]
    direction: Direction
    horizon_months: int = Field(ge=1, le=120)
    sensitivity: SensitivityRange | None = None
    valid_from: AwareDatetime
    valid_to: AwareDatetime | None = None
    evidence_ids: list[Identifier] = Field(min_length=1, max_length=50)
    visibility: Literal["private", "workspace"] = "private"
    previous_id: Identifier | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode="after")
    def valid_dates(self):
        if self.valid_to and self.valid_to <= self.valid_from:
            raise ValueError("The validity end must follow the start")
        return self


class FundAssessmentRequest(Contract):
    fund_id: Identifier
    finding_id: Identifier
    instrument_id: Identifier
    relationship_id: Identifier | None = None
    input_direction: Direction = "unknown"
    published_assumption_id: Identifier | None = None
    effect: Literal["supporting", "challenging", "neutral", "unresolved"]
    material_invalidation: bool = False
    comparison_id: Identifier | None = None
    catalyst_due_at: AwareDatetime | None = None
    novelty: Literal["new", "repeated", "unknown"] = "unknown"
    feedback: Literal["normal", "raise_review"] = "normal"
    rationale: str = Field(min_length=20, max_length=10000)
    evidence_ids: list[Identifier] = Field(min_length=1, max_length=50)
    visibility: Literal["private", "workspace"] = "private"
    previous_id: Identifier | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode="after")
    def material_challenge(self):
        if self.material_invalidation and (self.effect != "challenging" or self.published_assumption_id is None):
            raise ValueError("A material invalidation requires an explicitly challenged approved assumption")
        if self.effect == "neutral" and self.input_direction not in ("neutral", "unknown"):
            raise ValueError("A neutral assessment cannot assert a directional effect")
        return self


class RelevancePolicyRequest(Contract):
    fund_id: Identifier
    material_weight: FinancialDecimal = Field(default=Decimal("0.03"), gt=0, le=1)
    significant_relative_change: FinancialDecimal = Field(default=Decimal("0.10"), gt=0, le=10)
    urgent_days: int = Field(default=30, ge=1, le=365)
    rationale: str = Field(min_length=20, max_length=5000)
    previous_id: Identifier | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)


class FreezeRelevanceRequest(Contract):
    fund_id: Identifier
    finding_id: Identifier
    snapshot_id: Identifier
    visibility: Literal["private", "workspace"] = "private"
    include_private: bool = False
    expected_input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode="after")
    def no_implicit_share(self):
        if self.visibility == "workspace" and self.include_private:
            raise ValueError("Private assessments cannot enter a shared relevance snapshot")
        return self
