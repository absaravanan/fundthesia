"""Human research usefulness is independent of forecasting and engineering checks."""
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from services.investments.contracts import Contract
from services.investments.review_contracts import Identifier


class RegisterResearchProtocol(Contract):
    title: str = Field(min_length=5, max_length=160)
    fund_id: Identifier
    entity_ids: list[Identifier] = Field(min_length=1, max_length=100)
    insight_types: list[Identifier] = Field(default_factory=list, max_length=100)
    evaluator_id: Identifier
    visibility: Literal['private', 'workspace'] = 'private'
    mode: Literal['prospective', 'retrospective'] = 'prospective'
    split: Literal['development', 'held_out'] = 'development'
    window_start: AwareDatetime
    window_end: AwareDatetime
    top_k: int = Field(default=10, ge=1, le=100)
    include_samples: bool = False
    ranking_method: Literal['recorded_tier_then_recency_v1'] = 'recorded_tier_then_recency_v1'
    rationale: str = Field(min_length=20, max_length=3000)
    idempotency_key: str = Field(min_length=8, max_length=100)

    @model_validator(mode='after')
    def window(self):
        if self.window_start >= self.window_end or (self.window_end - self.window_start).days > 366:
            raise ValueError('Choose a nonempty evaluation window of at most 366 days')
        if self.mode == 'retrospective' and self.split == 'held_out':
            raise ValueError('Held-out evaluation requires prospective registration')
        if len(set(self.entity_ids)) != len(self.entity_ids) or len(set(self.insight_types)) != len(self.insight_types):
            raise ValueError('Universe filters must be unique')
        return self


class ResearchLabel(Contract):
    story_id: Identifier
    previous_id: Identifier | None = None
    relevance: bool | None = None
    novelty: bool | None = None
    materiality: int | None = Field(default=None, ge=0, le=3, strict=True)
    duplication: bool | None = None
    required_follow_up: bool | None = None
    rationale: str = Field(min_length=10, max_length=3000)
    idempotency_key: str = Field(min_length=8, max_length=100)


class ResearchMiss(Contract):
    evidence_id: Identifier
    previous_id: Identifier | None = None
    missed_development: bool
    rationale: str = Field(min_length=20, max_length=3000)
    idempotency_key: str = Field(min_length=8, max_length=100)
