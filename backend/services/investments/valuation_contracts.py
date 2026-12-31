"""Versioned, bounded equity-multiple inputs; no executable financial formulas."""
from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract, Currency, FinancialDecimal
from services.investments.review_contracts import Identifier

Nonnegative = Annotated[FinancialDecimal, Field(ge=0, le=1_000_000_000_000_000)]
Positive = Annotated[FinancialDecimal, Field(gt=0, le=1_000_000_000_000_000)]


class MultipleCase(Contract):
    name: Literal['bear', 'base', 'bull']
    earnings: Nonnegative | None = None
    diluted_shares: Positive | None = None
    exit_multiple: Annotated[FinancialDecimal, Field(ge=0, le=1000)] | None = None
    interim_distributions_per_share: Nonnegative | None = None
    rationale: str = Field(min_length=20, max_length=4000)
    weight: Annotated[FinancialDecimal, Field(ge=0, le=1)] | None = None


class AssumptionInputLink(Contract):
    published_assumption_id: Identifier
    case: Literal['bear', 'base', 'bull']
    field: Literal['earnings', 'diluted_shares', 'exit_multiple', 'interim_distributions_per_share', 'discount_rate', 'terminal_growth', 'terminal_cash_flow', 'net_debt', 'nonoperating_assets', 'minority_interest', 'preferred_equity', 'other_claims', 'cash_flows']
    rationale: str = Field(min_length=20, max_length=2000)


class MultipleDefinition(Contract):
    template: Literal['equity_multiple/v1'] = 'equity_multiple/v1'
    currency: Currency
    earnings_basis: str = Field(min_length=3, max_length=300)
    earnings_period_end: date
    exit_date: date
    share_basis: str = Field(min_length=20, max_length=2000)
    cases: list[MultipleCase] = Field(min_length=3, max_length=3)
    weights_rationale: str | None = Field(default=None, min_length=20, max_length=2000)
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=20)
    assumption_links: list[AssumptionInputLink] = Field(default_factory=list, max_length=20)
    sensitivity_earnings: list[Nonnegative] = Field(default_factory=list, max_length=9)
    sensitivity_multiples: list[Annotated[FinancialDecimal, Field(ge=0, le=1000)]] = Field(default_factory=list, max_length=9)
    sensitivity_shares: list[Positive] = Field(default_factory=list, max_length=9)
    sample: bool = False

    @model_validator(mode='after')
    def explicit_cases(self):
        if {case.name for case in self.cases} != {'bear', 'base', 'bull'}:
            raise ValueError('Choose exactly one bear, base and bull case')
        if self.earnings_period_end > self.exit_date:
            raise ValueError('Earnings period must end by the exit date')
        weighted = [case.weight for case in self.cases if case.weight is not None]
        if weighted and (len(weighted) != 3 or sum(weighted) != 1 or not self.weights_rationale):
            raise ValueError('Case weights require all three weights summing to one and an explicit rationale')
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError('Select distinct sources')
        if any(link.field not in ('earnings', 'diluted_shares', 'exit_multiple', 'interim_distributions_per_share') for link in self.assumption_links):
            raise ValueError('The linked input is not part of the equity multiple template')
        return self


class DCFCashFlow(Contract):
    payment_date: date
    amount: FinancialDecimal | None = None


class DCFCase(Contract):
    name: Literal['bear', 'base', 'bull']
    cash_flows: list[DCFCashFlow] = Field(min_length=1, max_length=10)
    discount_rate: Annotated[FinancialDecimal, Field(gt=0, le=1)] | None = None
    terminal_growth: Annotated[FinancialDecimal, Field(gt=-1, le='0.2')] | None = None
    terminal_cash_flow: Positive | None = None
    net_debt: FinancialDecimal | None = None
    nonoperating_assets: Nonnegative | None = None
    minority_interest: Nonnegative | None = None
    preferred_equity: Nonnegative | None = None
    other_claims: Nonnegative | None = None
    diluted_shares: Positive | None = None
    rationale: str = Field(min_length=20, max_length=4000)
    weight: Annotated[FinancialDecimal, Field(ge=0, le=1)] | None = None

    @model_validator(mode='after')
    def terminal_spread(self):
        if self.discount_rate is not None and self.terminal_growth is not None and self.terminal_growth >= self.discount_rate:
            raise ValueError('Terminal growth must be strictly below the discount rate')
        return self


class DCFDefinition(Contract):
    template: Literal['equity_fcff_dcf/v1']
    currency: Currency
    cash_flow_basis: Literal['fcff_after_tax_unlevered']
    discounting: Literal['end_period_actual_365']
    valuation_date: date
    share_basis: str = Field(min_length=20, max_length=2000)
    bridge_rationale: str = Field(min_length=20, max_length=4000)
    terminal_rationale: str = Field(min_length=20, max_length=4000)
    cases: list[DCFCase] = Field(min_length=3, max_length=3)
    weights_rationale: str | None = Field(default=None, min_length=20, max_length=2000)
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=20)
    assumption_links: list[AssumptionInputLink] = Field(default_factory=list, max_length=20)
    sensitivity_discount_rates: list[Annotated[FinancialDecimal, Field(gt=0, le=1)]] = Field(default_factory=list, max_length=9)
    sensitivity_growth_rates: list[Annotated[FinancialDecimal, Field(gt=-1, le='0.2')]] = Field(default_factory=list, max_length=9)
    sensitivity_shares: list[Positive] = Field(default_factory=list, max_length=9)
    sample: bool = False

    @model_validator(mode='after')
    def valid_dcf(self):
        if {case.name for case in self.cases} != {'bear', 'base', 'bull'}:
            raise ValueError('Choose exactly one bear, base and bull case')
        schedules = [[flow.payment_date for flow in case.cash_flows] for case in self.cases]
        for dates in schedules:
            if dates != sorted(set(dates)) or dates[0] <= self.valuation_date or dates[-1] > self.valuation_date + timedelta(days=3650):
                raise ValueError('Cash flow dates must be distinct, increasing and within ten years after the valuation date')
            # This template uses annual FCFF plus a constant-growth annual terminal stream.
            if any(not 330 <= (later - earlier).days <= 400 for earlier, later in zip(dates, dates[1:])):
                raise ValueError('This template requires annual cash flow periods; adjacent dates must be 330–400 days apart')
            if not 1 <= (dates[0] - self.valuation_date).days <= 400:
                raise ValueError('The first forecast cash flow must occur within 400 days of valuation')
        if schedules[1:] != [schedules[0], schedules[0]]:
            raise ValueError('All cases require the same cash flow payment dates')
        weights = [case.weight for case in self.cases if case.weight is not None]
        if weights and (len(weights) != 3 or sum(weights) != 1 or not self.weights_rationale):
            raise ValueError('Case weights require three explicit weights summing to one and a rationale')
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError('Select distinct source evidence')
        allowed = set(DCFCase.model_fields) - {'name', 'rationale', 'weight'}
        if any(link.field not in allowed for link in self.assumption_links):
            raise ValueError('The linked input is not part of this DCF template')
        return self


class SaveValuationModel(Contract):
    title: str = Field(min_length=3, max_length=200)
    fund_id: Identifier
    instrument_id: Identifier
    previous_id: Identifier | None = None
    visibility: Literal['private', 'workspace'] = 'private'
    consent_shared_selection: bool = False
    definition: MultipleDefinition | DCFDefinition
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode='after')
    def share(self):
        if self.visibility == 'workspace' and not self.consent_shared_selection:
            raise ValueError('Saving a workspace model requires explicit consent for the selected assumptions and sources')
        return self


class ValuationFX(Contract):
    from_currency: Currency
    to_currency: Currency
    rate: Positive
    effective_date: date
    evidence_id: Identifier
    rationale: str = Field(min_length=20, max_length=2000)


class ValuationSelection(Contract):
    model_revision_id: Identifier
    snapshot_id: Identifier
    price_observation_id: Identifier | None = None
    fx: ValuationFX | None = None
    max_price_age_days: int = Field(default=7, ge=1, le=30)


class ValuationRunRequest(ValuationSelection):
    knowledge_cutoff: AwareDatetime
    expected_preview_hash: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    idempotency_key: str = Field(min_length=8, max_length=200)
