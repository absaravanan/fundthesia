"""The reader output contract and the runtime insight-type schemas.

Readers are tool-less; their JSON must pass a strict schema (``additionalProperties: false``, capped string
lengths, enums). Insight types are pack config (``insight_type``): their ``schema`` is JSON Schema, turned
into a validator at run time, so a new type needs no code.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Label = Literal["irrelevant", "routine", "notable", "material"]


class TriageItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=64)
    label: Label
    p_material: float = Field(ge=0, le=1)
    reason: str = Field(default="", max_length=200)


class TriageBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[TriageItem] = Field(max_length=40)


class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str = Field(max_length=400)
    quote: str = Field(max_length=600)
    entity: str = Field(default="", max_length=120)
    date: str | None = Field(default=None, max_length=32)
    numbers: list[str] = Field(default_factory=list, max_length=8)


class ThesisImpact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thesis: str = Field(max_length=16)
    pillar: str | None = Field(default=None, max_length=16)
    impact: Literal["supports", "challenges", "neutral"]
    why: str = Field(default="", max_length=300)


class Forecast(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(max_length=16)
    direction: Literal["up", "down", "flat"]
    horizon_days: int = Field(ge=1, le=90, description='Number of forward retained trading observations, starting at the first retained session on or after the UTC date following capture. The capture-day price move is excluded.')
    p: float = Field(ge=0, le=1, strict=True, allow_inf_nan=False, description='Probability the stated direction matches the volatility-scaled market-model abnormal-return bucket at the horizon; flat is -0.25 <= scaled return < 0.25. This is not evidence confidence.')
    probability_event: Literal['direction_matches_scaled_abnormal_bucket/v1'] | None = Field(default=None,
        description='Explicitly declare the probability event for new forecasts. Omitted legacy semantics are not eligible for prospective probability evaluation.')
    basis: str = Field(default="", max_length=300)


class ReaderOutput(BaseModel):
    """What a tool-less reader returns for one story. The LLM never outputs a score."""

    model_config = ConfigDict(extra="forbid")
    relevant: bool
    type: str = Field(max_length=32)
    claim: str = Field(max_length=400)
    facts: list[Fact] = Field(default_factory=list, max_length=12)
    entities: list[str] = Field(default_factory=list, max_length=20)
    unregistered_names: list[str] = Field(default_factory=list, max_length=10)
    themes: list[str] = Field(default_factory=list, max_length=8)
    thesis_impacts: list[ThesisImpact] = Field(default_factory=list, max_length=6)
    forecast: Forecast | None = None
    falsifier: str | None = Field(default=None, max_length=300)
    swing_factor: str | None = Field(default=None, max_length=300)
    investment_take: str | None = Field(default=None, max_length=500)
    ai_team_take: str | None = Field(default=None, max_length=500)
    adopt: Literal["adopt", "trial", "ignore", "n/a"] = "n/a"
    how_to_try: str | None = Field(default=None, max_length=300)
    technical_detail: str | None = Field(default=None, max_length=800)
    novelty_note: str | None = Field(default=None, max_length=300)
    confidence: float = Field(default=0.5, ge=0, le=1)
    data_limitations: list[str] = Field(default_factory=list, max_length=6)
    type_fields: dict[str, Any] = Field(default_factory=dict)
    correction_of_earlier: bool = False


def type_validator(insight_type_body: dict[str, Any]):
    """JSON Schema validator for an insight type's ``type_fields`` (pack config → runtime)."""
    import jsonschema

    schema = dict(insight_type_body["front"]["schema"])
    schema.setdefault("type", "object")
    schema.setdefault("additionalProperties", False)
    return jsonschema.Draft202012Validator(schema)


def reader_schema_for(type_ids: list[str]) -> dict[str, Any]:
    """The JSON schema the reader sees, with ``type`` constrained to the pack's insight types."""
    js = ReaderOutput.model_json_schema()
    js["properties"]["type"] = {"enum": type_ids + ["other"]}
    return js
