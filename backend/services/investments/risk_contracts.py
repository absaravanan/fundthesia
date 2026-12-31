"""Explicit synchronized total returns; never infer total returns from price bars."""
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from services.investments.contracts import Contract, Currency
from services.investments.review_contracts import Identifier


class RiskPeriod(Contract):
    start: AwareDatetime
    end: AwareDatetime


class RiskInstrument(Contract):
    instrument_id: Identifier
    currency: Currency


class RiskDatasetInput(Contract):
    fund_id: Identifier
    previous_id: Identifier | None = None
    title: str = Field(min_length=3, max_length=200)
    source_name: str = Field(min_length=3, max_length=200)
    available_at: AwareDatetime
    base_currency: Currency
    total_return_basis: Literal['gross_distributions_reinvested', 'net_distributions_reinvested']
    adjustment_basis: str = Field(min_length=20, max_length=2000)
    fx_basis: str = Field(min_length=20, max_length=2000)
    calendar: str = Field(min_length=3, max_length=200)
    valuation_timezone: str = Field(min_length=1, max_length=100)
    close_alignment: str = Field(min_length=20, max_length=2000)
    periods: list[RiskPeriod] = Field(min_length=2, max_length=756)
    instruments: list[RiskInstrument] = Field(min_length=1, max_length=100)
    filename: str = Field(min_length=1, max_length=200)
    csv_text: Annotated[str, StringConstraints(strip_whitespace=False), Field(min_length=1, max_length=4_000_000)]
    evidence_ids: list[Identifier] = Field(min_length=1, max_length=20)
    source_authority: str = Field(min_length=20, max_length=2000)
    entitlement_basis: str = Field(min_length=20, max_length=2000)
    allow_report_export: bool = False
    visibility: Literal['private', 'workspace'] = 'private'
    consent_shared_selection: bool = False
    sample: bool = False

    @model_validator(mode='after')
    def aligned_calendar(self):
        try:
            ZoneInfo(self.valuation_timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError('Choose an explicit IANA valuation timezone') from exc
        if len({row.instrument_id for row in self.instruments}) != len(self.instruments):
            raise ValueError('Select distinct instrument identities')
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError('Select distinct source evidence')
        if len(self.instruments) * len(self.periods) > 50000:
            raise ValueError('This bounded dataset supports at most 50,000 instrument-period cells')
        for index, period in enumerate(self.periods):
            if period.end <= period.start or not 12 * 3600 <= (period.end - period.start).total_seconds() <= 7 * 86400:
                raise ValueError('Daily valuation periods must be ordered, between 12 hours and seven days')
            if index and period.start != self.periods[index - 1].end:
                raise ValueError('Declare consecutive common valuation periods; do not skip a missing period')
        if self.periods[-1].end > self.available_at:
            raise ValueError('Source availability cannot precede the end of its return observations')
        return self


class PreviewRiskDataset(RiskDatasetInput):
    pass


class SaveRiskDataset(RiskDatasetInput):
    expected_preview_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    attest_aligned_total_returns: Literal[True]
    idempotency_key: str = Field(min_length=8, max_length=200)


class RiskAccessChange(Contract):
    expected_revision: int = Field(ge=0)
    enabled: bool
    allow_report_export: bool
    rationale: str = Field(min_length=20, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=200)
