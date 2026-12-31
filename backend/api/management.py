"""Workspace-scoped management actions for research and console records.

Archive keeps referenced data and execution history. Configuration edits remain
versioned drafts and use the existing checked activation flow.
"""
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from jsonschema import ValidationError as SchemaError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import writer
from db.base import SessionLocal
from db.types import new_id, now, sha256
from services import audit
from services.auth import Principal, current_principal
from services.auth.permissions import permissions

router = APIRouter(prefix="/manage", tags=["management"])
CONFIG = {"agents": "agent", "model-settings": "model_profile", "instructions": "prompt", "skills": "skill", "workflows": "preset", "rules": "rules", "insight-types": "insight_type"}
ACCESS = {
    "entities": (None, None, "Operator or Admin"), "theses": (None, None, "Operator or Admin"),
    "holdings": (None, None, "Operator or Admin"), "reports": (None, None, "Analyst, Operator or Admin"),
    "connectors": ("console:view_connectors", "console:manage_connectors", "Operator or Admin"),
    "mcp-servers": ("console:view_tools", "console:manage_connectors", "Operator or Admin"),
    "schedules": ("console:view_schedules", "console:manage_schedules", "Operator or Admin"),
    "experiments": ("console:view_evals", "console:manage_agents", "Operator or Admin"),
    **{key: ("console:view_agents" if key in ("agents", "model-settings") else "console:view_knowledge", "console:manage_agents" if key in ("agents", "model-settings") else "console:manage_knowledge", "Operator or Admin") for key in CONFIG},
}
CAPABILITY = {"entities": "entities", "theses": "theses", "holdings": "portfolio", "reports": "reports"}


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict[str, Any] = Field(default_factory=dict)
    expected_revision: str | None = None
    reason: str = Field(default="Workspace management", max_length=1000)


def access(db, resource, p, write=False):
    if resource not in ACCESS:
        raise HTTPException(404, "unknown management area")
    read_permission, manage_permission, role = ACCESS[resource]
    granted = permissions(p)
    if read_permission and read_permission not in granted:
        raise HTTPException(403, f"requires {read_permission}")
    if resource in CAPABILITY:
        from services.workspaces.capabilities import require_path
        from services.workspaces.runtime import resolved_settings
        paths = {"entities": "/intel/entities", "theses": "/intel/theses", "holdings": "/intel/book", "reports": "/intel/reports"}
        require_path(resolved_settings(db, allow_archived=True), paths[resource])
    can_write = not p.read_only and p.at_least("analyst" if resource == "reports" else "operator") and (not manage_permission or manage_permission in granted)
    if write and not can_write:
        raise HTTPException(403, "Read-only account" if p.read_only else f"Editing requires {role} access in this workspace")
    return {"edit": can_write, "required_role": role, "reason": "This account is read-only." if p.read_only else "" if can_write else f"Your role is {p.role}. Editing requires {role} access in this workspace."}


def text(value, label, limit=10000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters")
    return value.strip()


def snapshot(row):
    value = jsonable_encoder({column.name: getattr(row, column.name) for column in row.__table__.columns if column.name not in ("secrets", "history")})
    if hasattr(row, "secrets"):
        from api.workspace_catalog import _credentials
        from infra.connectors.registry import get_connector_class
        from infra.connectors.secrets import split_config
        try:
            keys = get_connector_class(row.connector_type).spec.secret_fields()
        except KeyError:
            keys = ["token", "headers", "api_key", "password", "secret", "client_secret"]
        public, _ = split_config(value.get("config", {}), keys)
        value["config"] = _credentials(public, redact=True)
        value["credentials_revision"] = sha256(row.secrets or {})
    return value


def revision(row):
    return sha256(snapshot(row))


def item(row, values, archived=False, editable=True, reason=""):
    return {"id": row.id if hasattr(row, "id") else row.schedule_id if hasattr(row, "schedule_id") else row.connection_id,
            "name": values.get("name") or values.get("title") or values.get("ticker") or values.get("key"),
            "values": values, "revision": revision(row), "archived": archived, "editable": editable, "reason": reason}


def field(key, label, kind="text", default="", choices=None, required=False, immutable=False):
    return {"key": key, "label": label, "type": kind, "default": default, "choices": choices or [], "required": required, "immutable": immutable}


def records(db, resource, p, can_edit):
    from db.config_models import ConfigObject
    from db.eval_models import Trial
    from db.insight_models import Product
    from db.kg_models import Edge, Node
    from db.platform_models import Connection, Schedule
    from services.kg import register
    if resource in CONFIG:
        rows = list(db.scalars(select(ConfigObject).where(ConfigObject.kind == CONFIG[resource]).order_by(ConfigObject.key, ConfigObject.version.desc())))
        return [item(row, {"pack": row.pack, "key": row.key, "body": row.body}, row.status == "retired", can_edit) | {"status": row.status, "version": row.version} for row in rows]
    if resource == "entities":
        from services.workspaces import entities
        types = entities.definitions(db)[1]
        from services.workspaces.entity_types import classification
        nodes = list(db.scalars(select(Node).where(Node.redirect_to.is_(None)).order_by(Node.name)))
        return [item(node, {"id": node.id, "kind": value["kind"], "name": value["name"], "fields": value["fields"], "status": value["status"]}, value["status"] == "retired", can_edit) for node in nodes if classification(db, node, types) in {t["id"] for t in types} for value in [entities.project(db, node)]]
    if resource == "theses":
        from services.kg.queries import thesis_state
        return [item(node, {"id": node.id.split(":", 1)[-1], "title": node.name, "stance": (node.attrs or {}).get("stance") or "watch", "conviction": (node.attrs or {}).get("conviction") or "M", "about": thesis_state(db, node.id).get("about", []), "pillars": [{"id": pillar["id"].split(":")[-1], "text": pillar["text"], "falsifier": pillar.get("falsifier", "")} for pillar in thesis_state(db, node.id)["pillars"]]}, register.current_status(db, node.id) == "retired", can_edit) for node in db.scalars(select(Node).where(Node.kind == "thesis").order_by(Node.name))]
    if resource == "holdings":
        return [item(edge, {"fund": edge.src, "ticker": edge.dst.split(":", 1)[-1], "weight": (edge.attrs or {}).get("weight", 0)}, bool(edge.valid_to), can_edit) for edge in db.scalars(select(Edge).where(Edge.kind == "holds", Edge.superseded_at.is_(None)).order_by(Edge.src, Edge.dst))]
    if resource in ("connectors", "mcp-servers"):
        from infra.connectors.secrets import split_config
        out = []
        for row in db.scalars(select(Connection).order_by(Connection.name)):
            if (row.category == "mcp") != (resource == "mcp-servers"):
                continue
            from infra.connectors.registry import get_connector_class
            try:
                secret_fields = get_connector_class(row.connector_type).spec.secret_fields()
            except KeyError:
                secret_fields = ["token", "headers", "api_key", "password", "secret", "client_secret"]
            public, _ = split_config(row.config or {}, secret_fields)
            values = {"name": row.name, "type": row.connector_type, "description": row.description, "config": public, "secrets": {}, "tags": row.tags or [], "quiet_after_hours": row.quiet_after_hours}
            if resource == "mcp-servers":
                values = {"name": row.name, "description": row.description or "", "url": public.get("url", ""), "transport": public.get("transport", "streamable_http"), "categories": (row.meta or {}).get("categories", []), "read_only": (row.meta or {}).get("read_only", True), "secret_env": (row.meta or {}).get("secret_env") or "", "token": "", "headers": {}, "clear_token": False, "clear_headers": False, "quiet_after_hours": row.quiet_after_hours}
            out.append(item(row, values, bool((row.meta or {}).get("management_archived")), can_edit) | {"active": row.is_enabled, "credentials": sorted(key for key, value in (row.secrets or {}).items() if value), "toggle": True})
        return out
    if resource == "schedules":
        return [item(row, {"name": row.name, "cron": row.cron, "timezone": row.timezone, "target_kind": row.target_kind, "target": row.target, "target_args": row.target_args, "catchup": row.catchup, "timeout_s": row.timeout_s, "description": row.description, "max_concurrency": row.max_concurrency, "retry_max": row.retry_max, "retry_backoff_s": row.retry_backoff_s, "notify": row.notify}, bool((row.meta or {}).get("management_archived")), can_edit) | {"active": row.is_active} for row in db.scalars(select(Schedule).order_by(Schedule.name))]
    if resource == "experiments":
        return [item(row, {"title": row.hypothesis, "metric": row.metric or "", "config": row.config or {}}, row.decision == "archived", can_edit and row.decision in ("open", "archived"), "Decided experiments are retained as immutable evaluation history.") for row in db.scalars(select(Trial).order_by(Trial.created_at.desc()))]
    if resource == "reports":
        from db.workflow_privacy import workflow_is_private
        out = []
        for row in db.scalars(select(Product).order_by(Product.created_at.desc()).limit(500)):
            author = (row.sections or {}).get("management", {}).get("owner")
            editable = can_edit and (p.at_least("operator") or author == p.user_id or workflow_is_private(db, row.run_id))
            out.append(item(row, {"title": row.title, "kind": row.kind, "audience": row.audience or "", "body": row.body}, row.status == "archived", editable, "Only its author or an Operator/Admin can revise this report.") | {"status": row.status})
        return out
    return []


def form(db, resource, p):
    from services.workspaces.runtime import resolve, resolved_settings
    pack = resolve(db, allow_archived=True).default_pack
    if resource in CONFIG:
        kind = CONFIG[resource]
        defaults = {"agent": {"front": {"id": "new_agent", "trust_tier": "analyst", "model_role": "orchestrator", "tools": [], "max_tool_rounds": 4, "budget_usd": .25}, "text": "Describe the agent's research task."}, "model_profile": {"model": "", "max_output_tokens": 4096}, "prompt": {"front": {"id": "new_instruction", "version": 1, "role": "writer"}, "text": "Write source-supported research."}, "skill": {"front": {"id": "new_skill", "version": 1, "description": "Reusable research instructions"}, "text": "Describe the research steps."}, "preset": {"name": "new_workflow", "steps": []}, "rules": {"id": "new_rules", "table": {}}, "insight_type": {"front": {"id": "research", "version": 1, "schema": {"type": "object"}}, "text": "Describe this finding type."}}
        return [field("pack", "Configuration group", default=pack, required=True, immutable=True), field("key", "Identifier", required=True, immutable=True), field("body", "Configuration", "json", defaults[kind], required=True)]
    if resource == "entities":
        from services.workspaces.entities import definitions
        types = definitions(db)[1]
        return [field("id", "Identifier (type:name)", required=True, immutable=True), field("kind", "Record type", "select", types[0]["id"] if types else "", [t["id"] for t in types], True, True), field("name", "Name", required=True), field("fields", "Configured fields", "json", {}), field("status", "Tracking status", "select", "watch", ["core", "watch", "candidate"])]
    if resource == "theses":
        return [field("id", "Identifier", immutable=True, required=True), field("title", "Thesis", required=True), field("stance", "Stance", "select", "watch", ["long", "short", "watch", "neutral"]), field("conviction", "Conviction", "select", "M", ["H", "M", "L"]), field("about", "Related tickers", "json", []), field("pillars", "Supporting arguments", "json", [{"id": "p1", "text": "", "falsifier": ""}])]
    if resource == "holdings":
        return [field("fund", "Fund identifier", default=resolve(db, allow_archived=True).portfolio_fund or "", required=True, immutable=True), field("ticker", "Ticker", required=True, immutable=True), field("weight", "Portfolio weight (0 to 1)", "number", 0)]
    if resource == "mcp-servers":
        return [field("name", "Server name", required=True), field("description", "Description", "textarea"), field("url", "Server URL", "url", required=True), field("transport", "Transport", "select", "streamable_http", ["streamable_http", "sse", "http"]), field("categories", "Categories available to agents (one per line)", "lines", ["research"], required=True), field("read_only", "Allow research agents to call this server (read-only tools only)", "boolean", True), field("token", "Bearer token (blank keeps current value)", "password"), field("clear_token", "Remove stored bearer token", "boolean", False), field("headers", "Authentication headers to add or replace (encrypted JSON)", "secret_json", {}), field("clear_headers", "Remove stored authentication headers", "boolean", False), field("secret_env", "Optional environment variable for a fallback bearer token"), field("quiet_after_hours", "Stale after hours", "number", 24)]
    if resource == "connectors":
        from infra.connectors.registry import list_connector_types
        return [field("name", "Name", required=True), field("type", "Connector type", "select", "rss", [t["type"] for t in list_connector_types()], True, True), field("description", "Description", "textarea"), field("config", "Connection settings", "json", {"feeds": []}), field("secrets", "Credentials to add or replace (encrypted, never displayed)", "secret_json", {}), field("tags", "Tags (one per line)", "lines", []), field("quiet_after_hours", "Stale after hours", "number", 24)]
    if resource == "schedules":
        return [field("name", "Name", required=True), field("cron", "Schedule (cron)", default="0 8 * * *", required=True), field("timezone", "Timezone", default="Europe/Berlin", required=True), field("target_kind", "Work type", "select", "pipeline", ["pipeline", "connector", "agent"]), field("target", "Workflow or connection identifier", required=True), field("target_args", "Inputs", "json", {}), field("catchup", "Missed runs", "select", "once", ["once", "skip", "all"]), field("timeout_s", "Timeout in seconds", "number", 900), field("description", "Description", "textarea"), field("max_concurrency", "Maximum concurrent runs", "number", 1), field("retry_max", "Maximum retries", "number", 3), field("retry_backoff_s", "Retry delay in seconds", "number", 30), field("notify", "Notifications (on_success: never/findings/always, on_failure: true/false, audience or user_id)", "json", {"on_success": "never", "on_failure": True})]
    if resource == "experiments":
        return [field("title", "Hypothesis", "textarea", required=True), field("metric", "Metric", required=True), field("config", "Proposed configuration", "json", {})]
    if resource == "reports":
        settings = resolved_settings(db, allow_archived=True)
        return [field("title", "Title", required=True), field("kind", "Report type", "select", "memo", ["memo", "note", "digest", "book_review", "thesis_review"]), field("audience", "Research focus", "select", settings["default_audience"], [a["id"] for a in settings["audiences"] if a["id"] in p.audiences]), field("body", "Report content (Markdown)", "textarea", required=True)]
    return []


def automation_targets(db):
    from db.platform_models import Connection
    from infra.scheduler.pipelines import list_pipelines
    choices = [{"kind": "pipeline", "id": item["name"], "name": item["name"], "description": item["description"], "schema": item["params_schema"]} for item in list_pipelines()]
    choices += [{"kind": "connector", "id": row.connection_id, "name": row.name, "description": "Sync this source connection", "schema": {"type": "object", "properties": {"streams": {"type": "array", "items": {"type": "string"}}, "backfill_days": {"type": "integer", "minimum": 0}, "max_records": {"type": "integer", "minimum": 1}}}} for row in db.scalars(select(Connection).where(Connection.category != "mcp").order_by(Connection.name)) if not (row.meta or {}).get("management_archived")]
    from services.investments.agent_schedules import AgentReviewInput
    from services.workspaces.runtime import resolve
    configured = resolve(db)
    choices.append({'kind': 'agent', 'id': configured.default_agent, 'name': 'Portfolio supervisor',
        'description': 'Owner-bound portfolio review using the existing supervisor and specialists',
        'schema': AgentReviewInput.model_json_schema()})
    return choices


@router.get("/{resource}")
def catalog(resource: str, p: Principal = Depends(current_principal)):
    from infra.connectors.registry import list_connector_types
    with SessionLocal() as db:
        allowed = access(db, resource, p)
        return {"permissions": allowed, "fields": form(db, resource, p), "items": records(db, resource, p, allowed["edit"]),
                "connector_types": list_connector_types() if resource == "connectors" else [],
                "schedule_targets": automation_targets(db) if resource == "schedules" else [],
                "note": "Changes save as configuration drafts. Activation still requires checks and review." if resource in CONFIG else "Report revisions create a new draft and retain the original." if resource == "reports" else "MCP servers start disabled. Save the endpoint, categories and credentials, browse tools, then enable. Agents must also have these categories in their configuration. Agent calls only support read-only servers." if resource == "mcp-servers" else "New sources and automations start disabled. Archive retains records and history." if resource in ("connectors", "schedules") else "Archive keeps history and references; archived records can be restored."}


def locked(db, resource, identifier, p):
    from db.config_models import ConfigObject
    from db.eval_models import Trial
    from db.insight_models import Product
    from db.kg_models import Edge, Node
    from db.platform_models import Connection, Schedule
    model = ConfigObject if resource in CONFIG else {"entities": Node, "theses": Node, "holdings": Edge, "connectors": Connection, "mcp-servers": Connection, "schedules": Schedule, "reports": Product, "experiments": Trial}[resource]
    row = db.get(model, identifier, with_for_update=resource not in CONFIG)
    if row is not None and resource in CONFIG:
        from services.config import store
        store.lock_pack(db, row.pack)
        db.refresh(row, with_for_update=True)
    if row is None or (resource in CONFIG and row.kind != CONFIG[resource]) or (resource == "theses" and row.kind != "thesis") or (resource == "holdings" and row.kind != "holds"):
        raise HTTPException(404, "record not found")
    if resource in ("connectors", "mcp-servers") and (row.category == "mcp") != (resource == "mcp-servers"):
        raise HTTPException(404, "connection not found in this area")
    from db.workflow_privacy import workflow_is_private
    if resource == "reports" and not p.at_least("operator") and (row.sections or {}).get("management", {}).get("owner") != p.user_id and not workflow_is_private(db, row.run_id):
        raise HTTPException(403, "Only the report author or an Operator/Admin can change this report")
    if resource == "experiments" and row.decision not in ("open", "archived"):
        raise HTTPException(409, "Decided experiments are immutable; create a new experiment")
    return row


def save(db, resource, values, p, row=None):
    from db.eval_models import Trial
    from db.insight_models import Product
    from db.kg_models import Edge, Node
    from db.platform_models import Connection, Schedule
    from services.config import store
    from services.kg import register
    from services.workspaces.runtime import resolve
    pack = resolve(db).default_pack
    if resource in CONFIG:
        group, key = text(values.get("pack"), "Configuration group", 100), text(values.get("key"), "Identifier", 160)
        if row and (group, key) != (row.pack, row.key):
            raise ValueError("Configuration identity cannot be changed; create a new configuration")
        body = values.get("body")
        if not isinstance(body, dict):
            raise ValueError("Configuration must be an object")
        if row is None:
            body = dict(body)
            if isinstance(body.get("front"), dict):
                body["front"] = {**body["front"], "id": key}
            elif CONFIG[resource] in ("rules",): body["id"] = key
            elif CONFIG[resource] == "preset": body["name"] = key
        from api.workspace_catalog import _credentials
        _credentials(body)
        row = store.propose(db, pack=group, kind=CONFIG[resource], key=key, body=body, author=p.actor, change_note="Workspace management edit")
        return {"id": row.id, "configuration_draft": row.id}
    if resource == "entities":
        from services.workspaces import entities
        version = entities.definitions(db)[0]
        entity_id = row.id if row else text(values.get("id"), "Identifier", 200)
        result = entities.save(db, entity_id=entity_id, kind=text(values.get("kind"), "Record type", 64), name=text(values.get("name"), "Name", 200), fields=values.get("fields") or {}, status=values.get("status", "watch"), configuration_revision=version, actor=p.actor, create=row is None, expected_revision=entities.project(db, row)["revision"] if row else None)
        return {"id": result["id"]}
    if resource == "theses":
        from services.kg.seed import load_thesis
        identifier = row.id.split(":", 1)[-1] if row else text(values.get("id"), "Identifier", 64)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", identifier):
            raise ValueError("Use letters, numbers, hyphens or underscores in the identifier")
        if row is None and db.get(Node, "thesis:" + identifier):
            raise ValueError("Thesis identifier already exists")
        title = text(values.get("title"), "Thesis", 2000)
        pillars = values.get("pillars", [])
        if not isinstance(pillars, list) or len(pillars) > 100:
            raise ValueError("Supporting arguments must be a list of at most 100 objects")
        for argument in pillars:
            if not isinstance(argument, dict):
                raise ValueError("Each supporting argument must be an object")
            text(argument.get("id"), "Argument identifier", 64)
            text(argument.get("text"), "Argument text", 6000)
        if not isinstance(values.get("about", []), list):
            raise ValueError("Related tickers must be a list")
        if row:
            for edge in db.scalars(select(Edge).where(Edge.kind.in_(("about", "pillar_of")), Edge.superseded_at.is_(None), (Edge.src == row.id) | (Edge.dst == row.id))):
                edge.superseded_at = now()
            db.flush()
        identifier = load_thesis(db, {**values, "id": identifier, "title": title, "pillars": pillars}, pack=pack, actor=p.actor, at=now())
        thesis = db.get(Node, identifier)
        thesis.attrs = {**(thesis.attrs or {}), "conviction": values.get("conviction", "M")}
        return {"id": identifier}
    if resource == "holdings":
        from services.kg.seed import ensure_instrument
        fund = text(values.get("fund"), "Fund identifier", 200)
        parent = db.get(Node, fund)
        if not parent or parent.kind != "fund":
            raise ValueError("Select an existing fund from Directory")
        weight = float(values.get("weight", 0))
        if not 0 <= weight <= 1:
            raise ValueError("Portfolio weight must be between 0 and 1")
        ticker = text(values.get("ticker"), "Ticker", 80).upper()
        target = ensure_instrument(db, ticker, actor=p.actor)
        if row and (fund, target) != (row.src, row.dst):
            raise ValueError("Fund and ticker cannot change; create another holding")
        if row:
            row.superseded_at = now()
            db.flush()
        edge = register.add_edge(db, src=fund, dst=target, kind="holds", attrs={"weight": weight, "source": "manual", "author": p.user_id}, actor=p.actor, valid_from=now())
        return {"id": edge.id}
    if resource == "mcp-servers":
        categories = values.get("categories", [])
        if not isinstance(categories, list) or not categories or len(categories) > 30 or any(not isinstance(c, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", c) for c in categories):
            raise ValueError("Enter 1–30 categories using lowercase letters, numbers, hyphens or underscores")
        if not isinstance(values.get("read_only", True), bool):
            raise ValueError("Agent access must be a boolean")
        env = str(values.get("secret_env") or "").strip()
        if env and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", env):
            raise ValueError("Use an environment variable name, not its secret value")
        headers = values.get("headers") or {}
        if not isinstance(headers, dict) or any(not isinstance(k, str) or not isinstance(v, str) or "\n" in k + v or "\r" in k + v for k, v in headers.items()):
            raise ValueError("Authentication headers must be a JSON object of text names and values")
        secrets = {}
        if values.get("token"): secrets["token"] = text(values["token"], "Bearer token", 10000)
        if headers: secrets["headers"] = headers
        if values.get("clear_token"): secrets["token"] = None
        if values.get("clear_headers"): secrets["headers"] = None
        url = text(values.get("url"), "Server URL", 4000)
        from urllib.parse import urlsplit
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("Use an HTTP(S) server URL without embedded credentials or fragments")
        transport = values.get("transport", "streamable_http")
        if transport not in ("streamable_http", "sse", "http"):
            raise ValueError("Select a supported remote transport")
        result = save(db, "connectors", {"name": values.get("name"), "type": "mcp", "description": values.get("description", ""), "config": {"url": url, "transport": transport}, "secrets": secrets, "tags": ["mcp", *dict.fromkeys(categories)], "quiet_after_hours": values.get("quiet_after_hours", 24)}, p, row)
        connection = db.get(Connection, result["id"])
        connection.meta = {**(connection.meta or {}), "read_only": values.get("read_only", True), "secret_env": env or None}
        return result
    if resource == "connectors":
        import jsonschema

        from infra.connectors.registry import get_connector_class
        from infra.connectors.secrets import decrypt_all, merge_encrypted, split_config
        kind = text(values.get("type"), "Connector type", 100)
        try:
            if kind == "mcp":
                from types import SimpleNamespace
                spec = SimpleNamespace(category=SimpleNamespace(value="mcp"), config_schema={"type": "object", "required": ["url"], "properties": {"url": {"type": "string", "pattern": "^https?://"}, "transport": {"enum": ["streamable_http", "sse", "http"]}}}, secret_fields=lambda: ["token", "headers"])
            else:
                spec = get_connector_class(kind).spec
        except KeyError:
            if row is None:
                raise ValueError("Select a supported connector type")
            from types import SimpleNamespace
            spec = SimpleNamespace(category=SimpleNamespace(value=row.category), config_schema={"type": "object"}, secret_fields=lambda: ["token", "api_key", "password", "secret", "client_secret"])
        if row and row.connector_type != kind:
            raise ValueError("Connector type cannot change; create another connection")
        config = values.get("config") or {}
        if not isinstance(config, dict):
            raise ValueError("Connection settings must be an object")
        public, secret = split_config(config, spec.secret_fields())
        updates = values.get("secrets") or {}
        if not isinstance(updates, dict):
            raise ValueError("Credentials must be a JSON object")
        secret.update(updates)
        unknown = set(secret) - set(spec.secret_fields())
        if unknown:
            raise ValueError("Unsupported credential fields: " + ", ".join(sorted(unknown)))
        # Stored secrets satisfy required secret fields without returning their values.
        validation = {**public, **decrypt_all(row.secrets or {})} if row else dict(public)
        validation.update(secret)
        validation = {key: value for key, value in validation.items() if value is not None and value != ""}
        schema = spec.config_schema
        if row is None or not row.is_enabled:
            schema = {**schema, "required": [key for key in schema.get("required", []) if key not in spec.secret_fields()]}
        try:
            jsonschema.Draft202012Validator(schema).validate(validation)
        except SchemaError as exc:
            path = ".".join(str(part) for part in exc.absolute_path) or "required settings"
            raise ValueError(f"Connection settings are invalid. Check {path} against the provider's requirements. Disable the connection before removing required credentials.") from exc
        name = text(values.get("name"), "Name", 200)
        if row is None:
            identifier = new_id("conn")
            row = Connection(connection_id=identifier, connector_type=kind, name=name, slug=identifier, category=spec.category.value, is_enabled=False, owner_user_id=p.user_id, meta={"managed": True})
            db.add(row)
        row.name, row.description, row.config = name, str(values.get("description") or "")[:10000], public
        row.secrets = merge_encrypted(row.secrets, secret)
        tags = values.get("tags", [])
        if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
            raise ValueError("Tags must be a list of text values")
        row.tags = tags
        if kind == "mcp":
            row.meta = {**(row.meta or {}), "categories": [tag for tag in tags if tag != "mcp"], "read_only": (row.meta or {}).get("read_only", True)}
        hours = values.get("quiet_after_hours")
        row.quiet_after_hours = None if hours in (None, "") else int(hours)
        if row.quiet_after_hours is not None and row.quiet_after_hours < 1:
            raise ValueError("Stale interval must be positive")
        row.updated_at = now()
        db.flush()
        return {"id": row.connection_id}
    if resource == "schedules":
        from infra.scheduler.service import compute_initial_next_run, validate_schedule_fields
        name = text(values.get("name"), "Name", 200)
        keys = {"cron", "timezone", "target_kind", "target", "target_args", "catchup", "timeout_s", "max_concurrency", "retry_max", "retry_backoff_s", "description", "notify"}
        if not isinstance(values.get("target_args", {}), dict):
            raise ValueError("Inputs must be an object")
        notifications = values.get("notify", {})
        if not isinstance(notifications, dict) or notifications.get("on_success", "never") not in ("never", "findings", "always") or not isinstance(notifications.get("on_failure", True), bool):
            raise ValueError("Select a valid notification policy")
        for key in ("timeout_s", "max_concurrency", "retry_max", "retry_backoff_s"):
            if key in values and (not isinstance(values[key], int) or isinstance(values[key], bool)):
                raise ValueError(f"{key.replace('_', ' ')} must be a whole number")
        data = validate_schedule_fields({key: values[key] for key in keys if key in values}, db)
        target = next((choice for choice in automation_targets(db) if choice["kind"] == data.get("target_kind") and choice["id"] == data.get("target")), None)
        if target is None:
            raise ValueError("Select an available workflow or source connection")
        from jsonschema import Draft202012Validator
        try:
            Draft202012Validator(target["schema"]).validate(data.get("target_args", {}))
        except SchemaError as exc:
            raise ValueError("Inputs do not match the selected workflow or source requirements") from exc
        if data.get("target") == "workflow.preset":
            args = data.get("target_args", {})
            try:
                store.get_active(db, args.get("pack"), "preset", args.get("preset"), fallback_global=False)
            except (store.ConfigError, store.ConfigNotFound) as exc:
                raise ValueError("Select an active workflow in this workspace") from exc
        if row is None:
            identifier = new_id("schedule")
            row = Schedule(schedule_id=identifier, name=name, slug=identifier, is_active=False, owner_user_id=p.user_id)
            db.add(row)
        row.name = name
        for key, value in data.items():
            setattr(row, key, value)
        row.updated_at = now()
        if row.cron and row.timezone:
            compute_initial_next_run(row)
        return {"id": row.schedule_id}
    if resource == "experiments":
        if row is None:
            row = Trial(id=new_id("trial"), author=p.actor, decision="open", config_hash="")
            db.add(row)
        row.hypothesis = text(values.get("title"), "Hypothesis", 20000)
        row.metric = text(values.get("metric"), "Metric", 200)
        row.config = values.get("config") or {}
        row.config_hash = sha256(row.config)
        return {"id": row.id}
    if resource == "reports":
        audience = text(values.get("audience"), "Research focus", 64)
        if audience not in p.audiences:
            raise HTTPException(403, "Research focus is outside your workspace access")
        if values.get("kind", "memo") not in ("memo", "note", "digest", "book_review", "thesis_review"):
            raise ValueError("Select a supported report type")
        title, body = text(values.get("title"), "Title", 2000), text(values.get("body"), "Report content", 500000)
        sections = dict(row.sections or {}) if row else {}
        sections["management"] = {"owner": p.user_id, "supersedes": row.id if row else None, "manual": True}
        created = Product(id=new_id("prd"), kind=values.get("kind", "memo"), key=new_id("manual"), namespace=row.namespace if row else f"live:{p.workspace_id}", audience=audience, title=title, body=body, sections=sections, evidence_ids=list(row.evidence_ids or []) if row else [], insight_ids=list(row.insight_ids or []) if row else [], run_id=row.run_id if row else None, writer=p.actor, status="draft", lint={}, verify={"manual": True, "status": "unverified"})
        db.add(created)
        return {"id": created.id, "report_draft": created.id}
    raise ValueError("Unsupported resource")


def perform(db, resource, p, body, identifier=None):
    access(db, resource, p, write=True)
    row = locked(db, resource, identifier, p) if identifier else None
    if row and (not body.expected_revision or body.expected_revision != revision(row)):
        raise HTTPException(409, "This record changed. Reload it before saving.")
    from services.kg import register
    if row and (resource in CONFIG and row.status == "retired" or resource in ("entities", "theses") and register.current_status(db, row.id) == "retired" or resource in ("connectors", "mcp-servers", "schedules") and (row.meta or {}).get("management_archived")):
        raise HTTPException(409, "Restore or copy the archived record before editing")
    before = snapshot(row) if row else None
    result = save(db, resource, body.values, p, row)
    audit.record(db, actor=p.actor, action="management.update" if row else "management.create", target=result["id"], detail={"resource": resource, "before": before})
    db.commit()
    return result


@router.post("/{resource}", status_code=201)
def create(resource: str, body: Change, as_of: str | None = None, p: Principal = Depends(writer)):
    if as_of:
        raise HTTPException(409, "Historical views are read-only; return to live")
    with SessionLocal() as db:
        try:
            return perform(db, resource, p, body)
        except (ValueError, KeyError, IntegrityError, SchemaError) as exc:
            raise HTTPException(422, str(exc) if not isinstance(exc, IntegrityError) else "Identifier already exists or a referenced record is unavailable") from exc


@router.put("/{resource}/{identifier}")
def update(resource: str, identifier: str, body: Change, as_of: str | None = None, p: Principal = Depends(writer)):
    if as_of:
        raise HTTPException(409, "Historical views are read-only; return to live")
    with SessionLocal() as db:
        try:
            return perform(db, resource, p, body, identifier)
        except (ValueError, KeyError, IntegrityError, SchemaError) as exc:
            raise HTTPException(422, str(exc) if not isinstance(exc, IntegrityError) else "Record conflicts with another change") from exc


@router.post("/{resource}/{identifier}/{action}")
def archive_restore(resource: str, identifier: str, action: Literal["archive", "restore", "enable", "disable"], body: Change, as_of: str | None = None, p: Principal = Depends(writer)):
    from services.config import store
    from services.kg import register
    if as_of:
        raise HTTPException(409, "Historical views are read-only; return to live")
    with SessionLocal() as db:
        access(db, resource, p, write=True)
        row = locked(db, resource, identifier, p)
        if body.expected_revision != revision(row):
            raise HTTPException(409, "This record changed. Reload before continuing.")
        archived, before = action == "archive", snapshot(row)
        if action in ("enable", "disable"):
            if resource not in ("connectors", "mcp-servers"):
                raise HTTPException(422, "Enable and disable apply to connections only")
            from api.console import set_connection_active
            set_connection_active(db, row, action == "enable", p)
            db.commit()
            return {"id": identifier, "active": action == "enable"}
        try:
            if resource in CONFIG:
                if archived:
                    # Active consumers must be changed before retiring their dependency.
                    for other in store.list_objects(db, status="active"):
                        if other.id == row.id:
                            continue
                        def references(value):
                            if isinstance(value, str): return value in (row.key, f"{row.pack}/{row.key}", f"{row.kind}:{row.key}")
                            if isinstance(value, list): return any(references(v) for v in value)
                            if isinstance(value, dict): return any(references(v) for v in value.values())
                            return False
                        if row.status == "active" and references(other.body):
                            raise ValueError(f"Used by {other.kind} {other.key}. Update its references before archiving.")
                    store.set_status(db, row, "retired", actor=p.actor)
                else:
                    result = save(db, resource, {"pack": row.pack, "key": row.key, "body": row.body}, p)
                    db.commit()
                    return result
            elif resource in ("entities", "theses"):
                register.set_status(db, row.id, "retired" if archived else "watch", actor=p.actor, rationale=body.reason)
            elif resource == "holdings":
                if archived:
                    row.valid_to = now()
                else:
                    row.superseded_at = now()
                    register.add_edge(db, src=row.src, dst=row.dst, kind="holds", attrs=row.attrs, actor=p.actor, valid_from=now())
            elif resource in ("connectors", "mcp-servers", "schedules"):
                row.meta = {**(row.meta or {}), "management_archived": archived}
                if resource in ("connectors", "mcp-servers"): row.is_enabled = False
                else: row.is_active = False
                row.updated_at = now()
                if resource in ("connectors", "mcp-servers"):
                    from services.kg.reconcile import channel_for_connection
                    channel = channel_for_connection(db, row)
                    if channel: channel.status = "paused"
            elif resource == "reports":
                meta = (row.sections or {}).get("management", {})
                row.sections = {**(row.sections or {}), "management": {**meta, "archived_at": now().isoformat() if archived else None,
                    "archive_reason": body.reason if archived else None,
                    "previous_status": row.status if archived else meta.get("previous_status", "draft")}}
                row.status = "archived" if archived else meta.get("previous_status", "draft")
            elif resource == "experiments":
                row.decision = "archived" if archived else "open"
            audit.record(db, actor=p.actor, action="management." + action, target=identifier, detail={"resource": resource, "before": before, "reason": body.reason})
            db.commit()
            return {"id": identifier, "archived": archived}
        except (ValueError, KeyError) as exc:
            raise HTTPException(409, str(exc)) from exc
