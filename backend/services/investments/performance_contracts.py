"""Provider-reported performance is distinct from snapshot-weight research estimates."""
from datetime import date
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, StringConstraints, model_validator

from services.investments.contracts import Contract, Currency, FinancialDecimal
from services.investments.review_contracts import Identifier

Fraction = Annotated[FinancialDecimal, Field(ge=0, le=1)]
Return = Annotated[FinancialDecimal, Field(ge=-1, le=100)]


class PerformanceConventions(Contract):
    currency: Currency
    return_method: Literal['time_weighted_total_return']
    fee_basis: Literal['gross_of_fees', 'net_of_fees']
    benchmark_fee_basis: Literal['index_no_management_fees', 'gross_of_fees', 'net_of_fees', 'not_configured']
    corporate_actions: str = Field(min_length=20, max_length=1000)
    fx_treatment: str = Field(min_length=20, max_length=1000)
    calendar: str = Field(min_length=2, max_length=100)
    valuation_timezone: str = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def valid_zone(self):
        try:
            ZoneInfo(self.valuation_timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError('Choose an explicit IANA valuation timezone') from exc
        return self


class SaveFundBenchmark(Contract):
    fund_id: Identifier
    previous_id: Identifier | None = None
    benchmark_code: str | None = Field(default=None, min_length=1, max_length=200)
    benchmark_name: str | None = Field(default=None, min_length=1, max_length=200)
    conventions: PerformanceConventions
    rationale: str = Field(min_length=20, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode='after')
    def named_benchmark(self):
        if bool(self.benchmark_code) != bool(self.benchmark_name):
            raise ValueError('A benchmark needs both a stable provider code and a display name, or neither')
        if bool(self.benchmark_code) == (self.conventions.benchmark_fee_basis == 'not_configured'):
            raise ValueError('Benchmark fee treatment must be configured only when a benchmark is selected')
        return self


class SavePerformanceProvider(Contract):
    provider_code: str = Field(pattern=r'^[a-z][a-z0-9_]{0,63}$')
    previous_id: Identifier | None = None
    name: str = Field(min_length=3, max_length=200)
    adapter: Literal['performance_csv/v1'] = 'performance_csv/v1'
    connection_id: str | None = Field(default=None, max_length=200)
    fund_ids: list[Identifier] = Field(min_length=1, max_length=200)
    enabled: bool
    allow_workspace_display: bool
    allow_export: bool
    allow_report_export: bool = False
    authority_basis: str = Field(min_length=20, max_length=4000)
    entitlement_basis: str = Field(min_length=20, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=200)

    @model_validator(mode='after')
    def explicit_scope(self):
        if len(set(self.fund_ids)) != len(self.fund_ids):
            raise ValueError('Select distinct permitted funds')
        if self.enabled and not self.allow_workspace_display:
            raise ValueError('Enabled workspace imports require an explicit workspace display entitlement')
        return self


class PerformanceImportRequest(Contract):
    fund_id: Identifier
    provider_revision_id: Identifier
    benchmark_revision_id: Identifier
    source_record_key: str = Field(min_length=1, max_length=200)
    previous_record_id: Identifier | None = None
    title: str = Field(min_length=3, max_length=200)
    filename: str = Field(min_length=1, max_length=200)
    csv_text: Annotated[str, StringConstraints(strip_whitespace=False), Field(min_length=1, max_length=2_000_000)]
    conventions: PerformanceConventions
    benchmark_code: str | None = Field(default=None, min_length=1, max_length=200)
    contribution_method: Literal['provider_reported_arithmetic_period', 'unavailable']
    source_description: str = Field(min_length=20, max_length=4000)
    sample: bool = False
    idempotency_key: str = Field(min_length=8, max_length=200)


class ProviderContribution(Contract):
    instrument_id: Identifier
    instrument_name: str = Field(min_length=1, max_length=1000)
    contribution_fraction: FinancialDecimal
    method: Literal['provider_reported_arithmetic_period']


class PerformancePeriod(Contract):
    start: date
    end: date
    fund_return: Return | None = None
    benchmark_return: Return | None = None
    return_scope: Literal['whole_fund', 'known_sleeve']
    covered_weight_fraction: Fraction | None = None
    priced_weight_fraction: Fraction | None = None
    benchmark_covered_fraction: Fraction | None = None
    benchmark_priced_fraction: Fraction | None = None
    contribution_scope: Literal['complete', 'partial', 'unavailable']
    contributions: list[ProviderContribution] = Field(default_factory=list, max_length=200)
    residual_fraction: FinancialDecimal | None = None


class AcceptPerformanceImport(Contract):
    expected_preview_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    attest_provider_authority: bool

    @model_validator(mode='after')
    def confirmed(self):
        if not self.attest_provider_authority:
            raise ValueError('Explicitly confirm that this file is an authoritative report from the selected provider, under the configured entitlement')
        return self
