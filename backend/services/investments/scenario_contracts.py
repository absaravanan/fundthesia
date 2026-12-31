"""Explicit funded equity/cash changes, user-defined shocks and fund mandates."""
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract, Currency, FinancialDecimal
from services.investments.review_contracts import Identifier
from services.investments.valuation_contracts import ValuationFX

Weight = Annotated[FinancialDecimal, Field(ge=-5, le=5)]
Positive = Annotated[FinancialDecimal, Field(gt=0)]
Shock = Annotated[FinancialDecimal, Field(ge=-1, le=10)]


class TargetWeight(Contract):
    instrument_id: Identifier
    weight: Weight
    funding_rationale: str = Field(min_length=20, max_length=2000)


class ScenarioPrice(Contract):
    instrument_id: Identifier
    observation_id: Identifier | None = None
    fx: ValuationFX | None = None


class LiquidityInput(Contract):
    instrument_id: Identifier
    average_daily_value: Positive
    currency: Currency
    as_of: AwareDatetime
    evidence_id: Identifier
    rationale: str = Field(min_length=20, max_length=2000)


class InstrumentShock(Contract):
    instrument_id: Identifier
    unit: Literal['fraction']
    currency: Currency
    local_total_return: Shock
    fx_return: Shock | None = None


class StressCase(Contract):
    name: str = Field(min_length=3, max_length=100)
    rationale: str = Field(min_length=20, max_length=4000)
    shocks: list[InstrumentShock] = Field(default_factory=list, max_length=200)

    @model_validator(mode='after')
    def distinct_shocks(self):
        if len({shock.instrument_id for shock in self.shocks}) != len(self.shocks):
            raise ValueError('Choose one explicit shock per instrument in each case')
        return self


class ScenarioDefinition(Contract):
    base_currency: Currency
    nav: Positive
    nav_as_of: AwareDatetime
    nav_rationale: str = Field(min_length=20, max_length=2000)
    horizon_days: int = Field(ge=1, le=3650)
    changes: list[TargetWeight] = Field(min_length=1, max_length=100)
    prices: list[ScenarioPrice] = Field(default_factory=list, max_length=200)
    liquidity: list[LiquidityInput] = Field(default_factory=list, max_length=100)
    cases: list[StressCase] = Field(min_length=1, max_length=10)
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=20)
    sample: bool = False

    @model_validator(mode='after')
    def bounded_inputs(self):
        for key in ('changes', 'prices', 'liquidity'):
            values = getattr(self, key)
            if len({row.instrument_id for row in values}) != len(values):
                raise ValueError(f'Choose distinct instruments in {key}')
        if len({case.name for case in self.cases}) != len(self.cases):
            raise ValueError('Choose distinct stress case names')
        return self


class SaveScenario(Contract):
    title: str = Field(min_length=3, max_length=200)
    fund_id: Identifier
    snapshot_id: Identifier
    previous_id: Identifier | None = None
    visibility: Literal['private', 'workspace'] = 'private'
    consent_shared_selection: bool = False
    definition: ScenarioDefinition
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode='after')
    def share(self):
        if self.visibility == 'workspace' and not self.consent_shared_selection:
            raise ValueError('A workspace scenario requires consent to share the selected inputs')
        return self


class RiskAnnualization(Contract):
    periods_per_year: int = Field(ge=1, le=366)
    rationale: str = Field(min_length=20, max_length=2000)


class ScenarioSelection(Contract):
    scenario_revision_id: Identifier
    risk_dataset_id: Identifier | None = None
    risk_minimum_periods: int = Field(default=60, ge=20, le=252)
    risk_annualization: RiskAnnualization | None = None
    max_price_age_days: int = Field(default=7, ge=1, le=30)

    @model_validator(mode='after')
    def explicit_risk_selection(self):
        if self.risk_annualization and not self.risk_dataset_id:
            raise ValueError('Annualization requires an explicitly selected historical return dataset')
        return self


class ScenarioRunRequest(ScenarioSelection):
    knowledge_cutoff: AwareDatetime
    expected_preview_hash: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    idempotency_key: str = Field(min_length=8, max_length=200)


class ScenarioRebasePreview(Contract):
    source_revision_id: Identifier
    target_snapshot_id: Identifier
    title: str = Field(min_length=3, max_length=200)
    definition: ScenarioDefinition
    knowledge_cutoff: AwareDatetime
    max_price_age_days: int = Field(default=7, ge=1, le=30)
    rationale: str = Field(min_length=20, max_length=3000)


class SaveScenarioRebase(ScenarioRebasePreview):
    reviewed_baseline_changes: Literal[True]
    consent_shared_selection: bool = False
    expected_preview_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    idempotency_key: str = Field(min_length=8, max_length=200)


class MandateGroup(Contract):
    name: str = Field(min_length=2, max_length=100)
    kind: Literal['sector', 'theme']
    instrument_ids: list[Identifier] = Field(min_length=1, max_length=200)
    max_gross_weight: Annotated[FinancialDecimal, Field(ge=0, le=10)]


class MandateRules(Contract):
    max_position_abs_weight: Annotated[FinancialDecimal, Field(ge=0, le=5)] | None = None
    max_gross_exposure: Annotated[FinancialDecimal, Field(ge=0, le=10)] | None = None
    min_net_exposure: Weight | None = None
    max_net_exposure: Weight | None = None
    min_cash_weight: Annotated[FinancialDecimal, Field(ge=0, le=1)] | None = None
    max_trade_adv_fraction: Annotated[FinancialDecimal, Field(gt=0, le=10)] | None = None
    groups: list[MandateGroup] = Field(default_factory=list, max_length=50)
    rationale: str = Field(min_length=20, max_length=4000)

    @model_validator(mode='after')
    def consistent_limits(self):
        if self.min_net_exposure is not None and self.max_net_exposure is not None and self.min_net_exposure > self.max_net_exposure:
            raise ValueError('Minimum net exposure exceeds the maximum')
        if len({(group.kind, group.name) for group in self.groups}) != len(self.groups):
            raise ValueError('Choose distinct sector/theme groups')
        for group in self.groups:
            if len(set(group.instrument_ids)) != len(group.instrument_ids):
                raise ValueError('Group classifications must contain distinct instruments')
        return self


class SaveMandate(Contract):
    fund_id: Identifier
    previous_id: Identifier | None = None
    rules: MandateRules
    idempotency_key: str = Field(min_length=8, max_length=200)
