"""Strict financial contracts shared by portfolio imports and investment calculations."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

FinancialDecimal = Annotated[Decimal, Field(max_digits=30, decimal_places=12, allow_inf_nan=False)]
CalculatedDecimal = Annotated[Decimal, Field(max_digits=50, decimal_places=12, allow_inf_nan=False)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
ValueUnit = Literal["fraction", "percentage_points", "currency", "currency_per_share", "shares", "multiple", "count"]
PeriodKind = Literal["quarter", "annual", "instant", "trailing", "forward", "run_rate"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DecimalValue(Contract):
    value: FinancialDecimal
    unit: ValueUnit
    currency: Currency | None = None

    @model_validator(mode="after")
    def monetary_currency(self):
        if self.unit in ("currency", "currency_per_share") and not self.currency:
            raise ValueError("Monetary inputs require a currency")
        if self.unit not in ("currency", "currency_per_share") and self.currency:
            raise ValueError("A nonmonetary input cannot carry a currency")
        return self


class InvestmentContext(Contract):
    fund_id: str = Field(min_length=1, max_length=200)
    snapshot_id: str | None = Field(default=None, max_length=200)
    effective_at: AwareDatetime
    knowledge_cutoff: AwareDatetime


class MetricPeriod(Contract):
    start: date
    end: date
    kind: PeriodKind
    fiscal_year: int = Field(ge=1900, le=2300)
    fiscal_quarter: int | None = Field(default=None, ge=1, le=4)

    @model_validator(mode="after")
    def ordered_period(self):
        if self.end < self.start:
            raise ValueError("Period end precedes period start")
        if self.kind == "instant" and self.start != self.end:
            raise ValueError("An instant observation has one effective date")
        if self.kind == "quarter" and self.fiscal_quarter is None:
            raise ValueError("Quarterly periods require a fiscal quarter")
        return self


class Coverage(Contract):
    holdings_scope: Literal["complete_snapshot", "partial_disclosure", "legacy_unreconciled", "unavailable"]
    known_weight_fraction: FinancialDecimal | None = None
    priced_weight_fraction: FinancialDecimal | None = None
    unpriced_weight_fraction: FinancialDecimal | None = None
    undisclosed_weight_fraction: FinancialDecimal | None = None
    gross_exposure: FinancialDecimal | None = None
    net_exposure: FinancialDecimal | None = None
    sample_inputs: bool = False
    freshness_status: Literal["current", "stale", "unknown"] = "unknown"
    limitations: list[str] = Field(default_factory=list)


class PortfolioImportRequest(Contract):
    fund_id: str = Field(min_length=1, max_length=200)
    source_name: str = Field(min_length=1, max_length=200)
    filename: str = Field(min_length=1, max_length=200)
    csv_text: str = Field(min_length=1, max_length=2_000_000)
    effective_at: AwareDatetime
    scope: Literal["complete_snapshot", "partial_disclosure"]
    base_currency: Currency
    nav: FinancialDecimal | None = Field(default=None, gt=0)
    exposure_basis: Literal["long_only", "long_short"] = "long_only"
    weight_basis: Literal["fraction", "percent"] = "fraction"
    sample: bool = False
    mapping: dict[str, str] = Field(default_factory=dict, max_length=8)
    idempotency_key: str = Field(min_length=8, max_length=200)
    source_provenance: dict = Field(default_factory=dict)

    @field_validator("effective_at")
    @classmethod
    def no_future_positions(cls, value: datetime):
        from db.types import now
        if value > now():
            raise ValueError("A holdings snapshot cannot be future dated")
        return value


class AcceptPortfolioImport(Contract):
    expected_revision: str = Field(min_length=1, max_length=100)


class ImportIssue(Contract):
    row: int | None = None
    code: str
    message: str


class ImportedPosition(Contract):
    instrument_id: str
    name: str
    ticker: str | None = None
    asset_class: str
    currency: Currency
    quantity: FinancialDecimal | None = None
    market_value: FinancialDecimal | None = None
    weight: FinancialDecimal


class ImportValidation(Contract):
    valid: bool
    sample_inputs: bool = False
    method: str | None = None
    errors: list[ImportIssue] = Field(default_factory=list)
    warnings: list[ImportIssue] = Field(default_factory=list)
    positions: list[ImportedPosition] = Field(default_factory=list)
    net_weight: FinancialDecimal
    gross_weight: FinancialDecimal
    source_provenance: dict = Field(default_factory=dict)


class PortfolioImportView(Contract):
    id: str
    fund_id: str
    source_name: str
    filename: str
    effective_at: datetime
    recorded_at: datetime
    scope: str
    base_currency: str
    status: Literal["staged", "accepted"]
    revision: str
    snapshot_id: str | None
    validation: ImportValidation
    sample: bool
    validation_counts: dict[str, int] = Field(default_factory=dict)
    details_included: bool = True
    validation_page: dict[str, int | None] | None = None


class PortfolioSnapshotView(Contract):
    id: str
    fund_id: str
    source_name: str
    effective_at: datetime
    recorded_at: datetime
    base_currency: str
    nav: FinancialDecimal | None
    exposure_basis: str
    import_id: str
    positions: list[ImportedPosition]
    coverage: Coverage
    source_provenance: dict = Field(default_factory=dict)


class PortfolioSnapshotSummary(Contract):
    id: str
    fund_id: str
    source_name: str
    scope: Literal['complete_snapshot', 'partial_disclosure']
    effective_at: AwareDatetime
    recorded_at: AwareDatetime
    base_currency: Currency
    nav: FinancialDecimal | None
    exposure_basis: Literal['long_only', 'long_short']
    import_id: str
    accepted_by: str
    input_hash: str
    coverage: Coverage
    position_count: int = Field(ge=0)
    positions_included: Literal[False] = False
    source_provenance: dict = Field(default_factory=dict)


class PortfolioContextView(Contract):
    fund_id: str
    knowledge_cutoff: datetime
    snapshot: PortfolioSnapshotView | None
    coverage: Coverage
    imports: list[PortfolioImportView] = Field(default_factory=list)
    can_import: bool = False
