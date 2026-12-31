"""Validated generic defaults and the supported application capability catalog."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from services.workspaces.runtime import PERIODIC_TASKS, RuntimeSettings

CAPABILITIES = {
    "feed": {"label": "Overview", "path": "/intel"},
    "entities": {"label": "Directory", "path": "/intel/entities"},
    "reports": {"label": "Reports", "path": "/intel/reports"},
    "watch": {"label": "Monitoring", "path": "/intel/watch"},
    "chat": {"label": "Research", "path": "/intel/ask"},
    "quality": {"label": "Quality & evaluation", "path": "/admin/evals"},
    "portfolio": {"label": "Portfolio", "path": "/intel/book"},
    "benchmarking": {"label": "Trends", "path": "/intel/radar"},
    "theses": {"label": "Theses", "path": "/intel/theses"},
}
ID_PATTERN = r"^[a-z][a-z0-9_-]{0,63}$"
LEGACY_TECHNICAL_TYPES = ["open_model", "release", "capability", "pricing", "research"]
LEGACY_TECHNICAL_LANES = {"models": ["open_model", "release", "capability"], "techniques": ["research"], "pricing": ["pricing"]}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AudienceDefinition(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    presentation: Literal["generic", "investment", "technical"] = "generic"
    model_comparisons: bool = False
    insight_types: list[str] = Field(default_factory=list, max_length=100)
    lanes: dict[str, list[str]] = Field(default_factory=dict, max_length=20)
    digest_sections: dict[Literal["en", "de"], list[str]] = Field(default_factory=dict, max_length=2)
    minimum_tier: Literal["critical", "high", "medium", "low"] = "medium"

    @field_validator("digest_sections")
    @classmethod
    def valid_sections(cls, value):
        for headings in value.values():
            if not 1 <= len(headings) <= 20 or len(set(headings)) != len(headings):
                raise ValueError("digest sections require 1–20 distinct headings")
            if any(not heading.strip() or len(heading) > 100 or any(c in heading for c in "\n\r#") for heading in headings):
                raise ValueError("digest section headings must be plain single-line text of 1–100 characters")
        return value

    @model_validator(mode="after")
    def type_identifiers(self):
        import re
        if any(not re.fullmatch(ID_PATTERN, value) for value in [*self.insight_types, *self.lanes, *(value for values in self.lanes.values() for value in values)]):
            raise ValueError("audience filters require stable insight type/lane identifiers")
        if len(self.insight_types) != len(set(self.insight_types)) or any(len(values) > 100 or len(values) != len(set(values)) for values in self.lanes.values()):
            raise ValueError("audience filters require distinct bounded insight types")
        return self


DIRECTORY_SECTIONS = ("metrics", "contributors", "moves", "contracts", "exposure", "talent", "identities", "affiliations", "financials")
DEFAULT_DIRECTORY_METRICS = ["arr_usd_bn", "qoq_growth_pct", "cash_usd_bn", "headcount", "funding_usd_bn",
                             "contracted_compute_gw", "open_roles", "usd_per_mtok", "releases_90d"]


class ResearchPanels(StrictModel):
    metrics: list[str] = Field(default_factory=list, max_length=100)
    sections: list[Literal["metrics", "contributors", "moves", "contracts", "exposure", "talent", "identities", "affiliations", "financials"]] = Field(default_factory=list, max_length=9)

    @model_validator(mode="after")
    def identifiers(self):
        import re
        if len(self.metrics) != len(set(self.metrics)) or any(not re.fullmatch(ID_PATTERN, metric) for metric in self.metrics):
            raise ValueError("directory metrics require distinct stable identifiers")
        if len(self.sections) != len(set(self.sections)):
            raise ValueError("directory sections must be distinct")
        return self


class EntityDefinition(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=100)
    plural: str = Field(min_length=1, max_length=100)
    fields: dict[str, Any] = Field(default_factory=dict)
    node_kind: str | None = Field(default=None, pattern=ID_PATTERN)
    research: ResearchPanels = Field(default_factory=ResearchPanels)

    @field_validator("fields")
    @classmethod
    def valid_fields(cls, value):
        from services.workspaces.entity_schema import fields_schema
        fields_schema(value)
        return value




class ViewDefinition(StrictModel):
    capability: str
    label: str = Field(min_length=1, max_length=100)
    enabled: bool = True


class PublicationPolicy(StrictModel):
    verification: Literal["required"] = "required"
    review_required: bool = False
    scheduled_publication: bool = False


class OperationsSettings(StrictModel):
    source_update_tags: list[str] = Field(default_factory=list, max_length=100)
    monthly_budget_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    retention_days: int | None = Field(default=None, ge=1, description="Retention of raw ingested source payloads; published insights and private chats have separate lifecycles.")


class AgentPlanningSettings(StrictModel):
    """Workspace defaults for agent plans and goals; agent specs set the per-agent mode."""
    required_planning: bool = Field(default=True, description="Agents configured to plan must plan non-trivial tasks; off makes planning optional everywhere.")
    plan_nudge_limit: int | None = Field(default=None, ge=0, le=5, description="Times per turn an agent is sent back to close open plan steps; blank uses each agent's setting.")
    goal_max_turns: int | None = Field(default=None, ge=1, le=20, description="Default turn limit for a new goal.")
    goal_budget_usd: float | None = Field(default=None, ge=0, le=50, allow_inf_nan=False, description="Default cost limit for a new goal.")


VALUATION_TEMPLATES = ('equity_multiple/v1', 'equity_fcff_dcf/v1')


class MonitorLimits(StrictModel):
    max_active_shared: int | None = Field(default=None, ge=1, le=10000)
    max_active_private_per_member: int | None = Field(default=None, ge=1, le=10000)
    minimum_interval_minutes: int | None = Field(default=None, ge=2, le=1440)


class InvestmentSettings(StrictModel):
    enabled_valuation_templates: list[Literal['equity_multiple/v1', 'equity_fcff_dcf/v1']] = Field(default_factory=list, max_length=2)
    monitor_limits: MonitorLimits | None = None

    @field_validator('enabled_valuation_templates')
    @classmethod
    def distinct_templates(cls, value):
        if len(value) != len(set(value)):
            raise ValueError('Enable each valuation template at most once')
        return value


class WorkspaceSettings(StrictModel):
    schema_version: Literal[1] = 1
    runtime: RuntimeSettings = Field(default_factory=RuntimeSettings)
    audiences: list[AudienceDefinition] = Field(default_factory=lambda: [AudienceDefinition(id="general", name="General")], min_length=1, max_length=100)
    default_audience: str = "general"
    entity_types: list[EntityDefinition] = Field(default_factory=lambda: [EntityDefinition(id="organization", name="Organization", plural="Organizations")], max_length=100)
    views: list[ViewDefinition] = Field(default_factory=lambda: [ViewDefinition(capability=c, label=CAPABILITIES[c]["label"]) for c in ("feed", "chat", "entities", "watch", "reports", "quality")], min_length=1, max_length=30)
    landing_capability: str = "feed"
    publication: PublicationPolicy = Field(default_factory=PublicationPolicy)
    operations: OperationsSettings = Field(default_factory=OperationsSettings)
    agent_planning: AgentPlanningSettings = Field(default_factory=AgentPlanningSettings)
    investment: InvestmentSettings | None = None

    @model_validator(mode="after")
    def references(self):
        for label, values in (("audience", [a.id for a in self.audiences]), ("entity type", [e.id for e in self.entity_types]), ("view", [v.capability for v in self.views])):
            if len(values) != len(set(values)):
                raise ValueError(f"duplicate {label} identifier")
        if self.default_audience not in {a.id for a in self.audiences}:
            raise ValueError("default_audience must reference a configured audience")
        for v in self.views:
            if v.capability not in CAPABILITIES:
                raise ValueError(f"unsupported capability: {v.capability}")
            v.label = CAPABILITIES[v.capability]["label"]
        if self.landing_capability not in {v.capability for v in self.views if v.enabled}:
            raise ValueError("landing_capability must reference an enabled view")
        return self


def generic_settings() -> dict:
    return WorkspaceSettings().model_dump(mode="json")


def frontier_settings() -> dict:
    return WorkspaceSettings(
        runtime=RuntimeSettings(default_pack="frontier", default_agent="orchestrator", monitor_preset="frontier.events",
                                portfolio_fund="fund:bit_global_technology_leaders", periodic_tasks=sorted(PERIODIC_TASKS)),
        audiences=[AudienceDefinition(id="investment", name="Investment", description="Holdings, exposure and theses", presentation="investment"),
                   AudienceDefinition(id="ai_team", name="AI team", description="Adoption, trials and technical implications", presentation="technical", model_comparisons=True,
                                      insight_types=LEGACY_TECHNICAL_TYPES, lanes=LEGACY_TECHNICAL_LANES),
                   AudienceDefinition(id="ops", name="Operations"), AudienceDefinition(id="preview", name="Preview")],
        default_audience="investment",
        entity_types=[EntityDefinition(id="issuer", name="Company", plural="Companies", research=ResearchPanels(sections=["financials"])), EntityDefinition(id="lab", name="Lab", plural="Labs", research=ResearchPanels(metrics=list(DEFAULT_DIRECTORY_METRICS), sections=["metrics", "contributors", "moves", "contracts", "exposure", "talent", "financials"])), EntityDefinition(id="model", name="Model", plural="Models"), EntityDefinition(id="person", name="Person", plural="People", research=ResearchPanels(sections=["identities", "affiliations"]))],
        views=[ViewDefinition(capability=c, label=CAPABILITIES[c]["label"])
               for c in ("feed", "chat", "portfolio", "theses", "entities", "benchmarking", "watch", "reports", "quality")],
        investment=InvestmentSettings(enabled_valuation_templates=list(VALUATION_TEMPLATES)),
        publication=PublicationPolicy(scheduled_publication=True),
        operations=OperationsSettings(source_update_tags=["frontier"]),
    ).model_dump(mode="json")
