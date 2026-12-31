"""Generate the model ownership inventory without connecting to a database.

Run: python -m services.workspaces.inventory > ../docs/WORKSPACE_OWNERSHIP.md
This inventories schema columns, not proof that a query or worker is isolated.
"""
import db.all_models  # noqa: F401
from db.base import Base

DEPLOYMENT = {"users", "api_tokens", "auth_sessions", "login_codes", "oauth_states", "ops_heartbeats"}
DIRECTORY = {"workspaces", "workspace_members", "workspace_config_revisions"}
MIXED = {"budgets", "audit_log"}
PRIVATE = {"insight_drafts", "conversations", "agent_thread_owners", "background_tasks", "thread_activity", "task_notifications",
           "thread_messages", "watchlists", "read_cursors", "notification_receipts",
           "llm_calls", "spend_reservations", "budget_events", "llm_cache", "llm_held_calls", "llm_batches",
           "block_cache", "dead_letters", "job_idempotency"}
CHILDREN = {
    "chat_messages": "conversations", "chat_turns": "conversations", "chat_events": "chat_turns",
    "document_chunks": "knowledge_items", "connection_streams": "connections",
    "connector_runs": "connections", "schedule_runs": "schedules", "step_runs": "workflow_runs",
    "source_snapshots": "items", "source_revisions": "items", "story_items": "stories + items",
    "story_timeline": "stories + workflow_runs", "item_embeddings": "items", "why_flagged": "insights",
}
VISIBILITY = {"evidence", "knowledge_items", "notifications", "feedback", "products", "operation_approvals"}


def ownership(name):
    if name in DEPLOYMENT:
        return "Deployment / identity", "Explicit platform operation; session workspace is a preference, not authorization"
    if name in DIRECTORY:
        return "Workspace directory/settings", "Explicit membership and role checks; directory listing is identity-scoped"
    if name in MIXED:
        return "Deployment + workspace scopes", "Explicit scope discriminator and workspace attribution; no implicit global aggregation"
    if name in PRIVATE:
        return "Private within workspace", "Workspace + owner check for reads, writes, workers and indirect references"
    model = next((m.class_ for m in Base.registry.mappers if m.local_table.name == name), None)
    parents = [label for marker, label in (("__workflow_parent_column__", "workflow run"),
               ("__insight_parent_column__", "insight"), ("__story_parent_column__", "story")) if getattr(model, marker, None)]
    if parents:
        return "Child of " + " + ".join(parents), "Workspace and private parent visibility, including direct IDs, aggregates and writes"
    if name in CHILDREN:
        return f"Child of {CHILDREN[name]}", "Required scoped parent relationship; enforce same-workspace joins"
    if name in VISIBILITY:
        return "Workspace + explicit visibility", "Separate shared published content from creator-private drafts/material"
    return "Workspace-shared", "Workspace ownership for reads/writes, stable keys, replay, caching and background processing"


def render():
    lines = ["# Workspace ownership inventory", "", "Generated from current ORM metadata by `python -m services.workspaces.inventory`.",
             "", "This is a migration inventory, not an isolation certificate. A workspace column alone does not prove access enforcement.",
             "", "| Table | Intended ownership | Current ownership column | Required convention |", "|---|---|---|---|"]
    tables = sorted(Base.metadata.tables.values(), key=lambda t: t.name)
    for table in tables:
        category, rule = ownership(table.name)
        current = "`workspace_id`" if "workspace_id" in table.c else "None"
        if table.name == "workspaces":
            current = "`id` (workspace identity)"
        lines.append(f"| `{table.name}` | {category} | {current} | {rule} |")
    lines.extend(["", f"ORM tables inventoried: **{len(tables)}**.", "", "## Non-ORM state and execution paths", "",
                  "| Store/path | Required ownership |", "|---|---|",
                  "| LangGraph checkpoints, checkpoint blobs and writes | Workspace + thread owner; guard every checkpoint read/resume |",
                  "| LangGraph key/value store and agent memory | Workspace namespace + explicit shared/private visibility; private entries also require user |",
                  "| Procrastinate jobs and deferred wakeups | Persist workspace, actor, permissions and pinned configuration; revalidate before execution/delivery |",
                  "| Blob store, virtual files and sandbox mounts | Workspace-qualified authorization; private material also requires owner; no symlink bypass |",
                  "| In-memory caches, browser stores and model caches | Workspace + configuration revision; owner scope for private inputs/results |",
                  "| Outgoing webhooks, email and notification streams | Destination and subscription ownership; no private provenance in shared payloads |",
                  "| Raw SQL, CLI scripts, imports, backup/restore and maintenance | Explicit target workspace or separately authorized deployment operation |", ""])
    return "\n".join(lines)


if __name__ == "__main__":
    print(render())
