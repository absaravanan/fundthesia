"""Resolve generic runtime defaults from one workspace's versioned settings.

The legacy fallback is isolated here; changing a workspace's display name never
selects behavior. New workspaces always store explicit generic runtime settings.
"""
from pydantic import BaseModel, ConfigDict, Field, field_validator

PERIODIC_TASKS = frozenset({
    "platform.watchdog", "platform.housekeeping", "llm.replay_held", "llm.collect_batches", "kg.reconcile_nightly",
    "push.websub_sync", "push.jetstream", "kg.resolve", "kg.contributors", "kg.id_recheck", "ingest.fundamentals",
    "ingest.form_d", "ingest.discovery_daily", "ingest.discovery_weekly", "ops.watchdog", "ops.outbox",
    "ops.canary", "ops.parquet_export", "ops.canary_check", "evals.settlement", "ops.retention",
    "ops.delivery_outbox", "insights.expire_followups", "insights.retract_deleted", "signals.daily",
    "signals.weekly", "register.daily_tick", "investments.maintenance",
})
COMMON_PERIODIC_TASKS = ["platform.watchdog", "platform.housekeeping", "ops.watchdog", "ops.outbox",
                         "ops.parquet_export", "ops.retention", "ops.delivery_outbox",
                         "insights.expire_followups", "insights.retract_deleted"]


class RuntimeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    default_pack: str = Field(default="research", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    default_agent: str = Field(default="research_assistant", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    monitor_preset: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_.-]{0,127}$")
    portfolio_fund: str | None = Field(default=None, min_length=1, max_length=200)
    periodic_tasks: list[str] = Field(default_factory=lambda: list(COMMON_PERIODIC_TASKS), max_length=100)

    @field_validator("periodic_tasks")
    @classmethod
    def valid_tasks(cls, tasks):
        if len(tasks) != len(set(tasks)) or not set(tasks) <= PERIODIC_TASKS:
            raise ValueError("periodic_tasks must contain unique supported task identifiers")
        return tasks


def settings_body(workspace, revision):
    """Enrich old immutable settings in memory, without rewriting their hashes."""
    from services.workspaces.settings import LEGACY_TECHNICAL_LANES, LEGACY_TECHNICAL_TYPES, WorkspaceSettings
    body = dict(revision.body)
    body["audiences"] = [dict(audience) for audience in body["audiences"]]
    if workspace.created_by == "migration":
        body["operations"] = {"source_update_tags": ["frontier"], **body.get("operations", {})}
        for audience in body["audiences"]:
            if "presentation" not in audience:
                audience["presentation"] = {"investment": "investment", "ai_team": "technical"}.get(audience["id"], "generic")
                if audience["id"] == "ai_team":
                    audience.setdefault("model_comparisons", True)
                    audience.setdefault("insight_types", LEGACY_TECHNICAL_TYPES)
                    audience.setdefault("lanes", LEGACY_TECHNICAL_LANES)
    if "runtime" not in body:
        body["runtime"] = (RuntimeSettings(default_pack="frontier", default_agent="orchestrator", monitor_preset="frontier.events")
                           if workspace.created_by == "migration" else RuntimeSettings()).model_dump(mode="json")
    if workspace.created_by == "migration" and "periodic_tasks" not in revision.body.get("runtime", {}):
        body["runtime"] = {**body["runtime"], "periodic_tasks": sorted(PERIODIC_TASKS - {"investments.maintenance"})}
    if workspace.created_by == "migration" and "monitor_preset" not in revision.body.get("runtime", {}):
        body["runtime"] = {**body["runtime"], "monitor_preset": "frontier.events"}
    if workspace.created_by == "migration" and "portfolio_fund" not in revision.body.get("runtime", {}):
        body["runtime"] = {**body["runtime"], "portfolio_fund": "fund:bit_global_technology_leaders"}
    # Normalize existing development revisions without rewriting integrity hashes.
    from services.workspaces.settings import CAPABILITIES, DEFAULT_DIRECTORY_METRICS
    body["entity_types"] = [dict(entity) for entity in body["entity_types"]]
    views = {}
    for original in body["views"]:
        view = dict(original)
        options = view.pop("directory", None)
        if view["capability"] == "labs":
            if options:
                for entity in body["entity_types"]:
                    if entity["id"] == options["entity_type"]:
                        entity.setdefault("research", {key: options.get(key, []) for key in ("metrics", "sections")})
            elif workspace.created_by == "migration":
                for entity in body["entity_types"]:
                    if entity["id"] == "lab":
                        entity.setdefault("research", {"metrics": list(DEFAULT_DIRECTORY_METRICS),
                            "sections": ["metrics", "contributors", "moves", "contracts", "exposure", "talent", "financials"]})
            if workspace.created_by == "migration":
                for entity in body["entity_types"]:
                    if entity["id"] == "person":
                        entity.setdefault("research", {"sections": ["identities", "affiliations"]})
            view["capability"] = "entities"
        capability = view["capability"]
        if capability in views:
            views[capability]["enabled"] = views[capability].get("enabled", True) or view.get("enabled", True)
        else:
            view["label"] = CAPABILITIES.get(capability, {}).get("label", view["label"])
            views[capability] = view
    body["views"] = list(views.values())
    if body.get("landing_capability") == "labs":
        body["landing_capability"] = "entities"
    # Compatibility for revisions saved before explicit template controls. New
    # validated configurations carry investment=null unless explicitly enabled.
    if 'investment' not in body and any(view['capability'] == 'portfolio' and view.get('enabled', True) for view in body['views']):
        from services.workspaces.settings import VALUATION_TEMPLATES
        body['investment'] = {'enabled_valuation_templates': list(VALUATION_TEMPLATES)}
    return WorkspaceSettings.model_validate(body).model_dump(mode="json")


def resolved_settings(db, *, pinned=True, allow_archived=False) -> dict:
    from sqlalchemy import select

    from db.types import sha256
    from db.workspace_models import Workspace, WorkspaceConfigRevision
    from infra.workspace import current_scope
    from services.workspaces import WorkspaceError
    scope = current_scope()
    workspace = db.get(Workspace, scope.workspace_id)
    if workspace is None or (workspace.status != "active" and not allow_archived):
        raise WorkspaceError("workspace runtime is unavailable")
    version = (scope.configuration_revision if pinned else None) or workspace.active_revision
    revision = db.scalar(select(WorkspaceConfigRevision).where(WorkspaceConfigRevision.workspace_id == workspace.id,
                         WorkspaceConfigRevision.version == version, WorkspaceConfigRevision.activated_at.is_not(None)))
    if revision is None or sha256(revision.body) != revision.body_hash:
        raise WorkspaceError("workspace runtime settings are unavailable or changed")
    return settings_body(workspace, revision)


def resolve(db, *, pinned=True, allow_archived=False) -> RuntimeSettings:
    return RuntimeSettings.model_validate(resolved_settings(db, pinned=pinned, allow_archived=allow_archived)["runtime"])


def default_pack() -> str:
    from db.base import SessionLocal
    with SessionLocal() as db:
        return resolve(db).default_pack


def legacy_portfolio_fund(db):
    """Known provenance of reviews written before per-workspace fund selection."""
    from sqlalchemy import select

    from db.workspace_models import Workspace, WorkspaceConfigRevision
    from infra.workspace import workspace_id
    workspace = db.get(Workspace, workspace_id())
    if workspace is None or workspace.created_by != "migration":
        return None
    initial = db.scalar(select(WorkspaceConfigRevision).where(WorkspaceConfigRevision.workspace_id == workspace.id,
                        WorkspaceConfigRevision.version == 1))
    return settings_body(workspace, initial)["runtime"]["portfolio_fund"] if initial else None


def validate_references(db, settings: dict) -> None:
    from services.config import store
    from services.workspaces import WorkspaceError
    runtime = RuntimeSettings.model_validate(settings["runtime"])
    available_types = {row.key for row in store.list_objects(db, kind="insight_type")}
    for audience in settings["audiences"]:
        referenced = {*audience.get("insight_types", []), *(item for values in audience.get("lanes", {}).values() for item in values)}
        if not referenced <= available_types:
            raise WorkspaceError("audience filters must reference active workspace insight types")
    if runtime.portfolio_fund:
        from db.kg_models import Node
        fund = db.get(Node, runtime.portfolio_fund)
        if fund is None or fund.kind != "fund":
            raise WorkspaceError("portfolio_fund must reference a fund in this workspace")
    for kind, key in (("pack", runtime.default_pack), ("agent", runtime.default_agent), ("preset", runtime.monitor_preset)):
        if key is None:
            continue
        try:
            store.get_active(db, runtime.default_pack, kind, key, fallback_global=kind == "agent")
        except store.ConfigNotFound as exc:
            raise WorkspaceError(f"runtime references an unavailable {kind}: {key}") from exc
