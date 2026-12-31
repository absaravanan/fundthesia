"""Forecast protocol fields are committed before the forecast observation period."""
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract
from services.investments.review_contracts import Identifier

Ticker = Annotated[str, Field(pattern=r'^[A-Z0-9^][A-Z0-9.^=_-]{0,19}$')]


class RegisterForecastProtocol(Contract):
    title: str = Field(min_length=5, max_length=160)
    fund_id: Identifier
    tickers: list[Ticker] = Field(min_length=1, max_length=20)
    source: Literal['single', 'judge']
    forecast_channel: Literal['published', 'shadow'] = 'published'
    horizon_days: int = Field(ge=1, le=90)
    directions: list[Literal['up', 'down', 'flat']] = Field(min_length=1, max_length=3)
    prompt_refs: list[str] = Field(default_factory=list, max_length=20)
    window_start: AwareDatetime
    window_end: AwareDatetime
    outcome_cutoff: AwareDatetime
    declared_training_cutoff: AwareDatetime
    training_provenance: str = Field(min_length=30, max_length=3000)
    mode: Literal['prospective', 'retrospective'] = 'prospective'
    split: Literal['development', 'held_out'] = 'development'
    visibility: Literal['private', 'workspace'] = 'private'
    include_samples: bool = False
    reference_probability: float = Field(ge=0, le=1, strict=True, allow_inf_nan=False)
    reference_basis: str = Field(min_length=30, max_length=3000)
    min_resolved_forecasts: int = Field(default=30, ge=10, le=1000)
    min_story_clusters: int = Field(default=20, ge=10, le=500)
    idempotency_key: str = Field(min_length=8, max_length=100)

    @model_validator(mode='after')
    def valid_period(self):
        if self.source == 'single' and self.forecast_channel == 'shadow':
            raise ValueError('Shadow-channel evaluation applies to judge forecasts, separately from original published calls')
        if not self.declared_training_cutoff < self.window_start < self.window_end <= self.outcome_cutoff:
            raise ValueError('Training must precede the forecast window; its end must not exceed the outcome cutoff')
        if (self.outcome_cutoff - self.window_start).days > 730:
            raise ValueError('The forecast and outcome observation period must be at most 730 days')
        if self.mode == 'retrospective' and self.split == 'held_out':
            raise ValueError('Held-out forecast evaluation requires prospective registration')
        for values in (self.tickers, self.directions, self.prompt_refs):
            if len(values) != len(set(values)):
                raise ValueError('Forecast selectors must be unique')
        if any(not value.strip() or len(value) > 300 for value in self.prompt_refs):
            raise ValueError('Prompt lineage selectors must be nonempty and bounded')
        return self
