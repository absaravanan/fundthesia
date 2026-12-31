# Workspace ownership inventory

Generated from current ORM metadata by `python -m services.workspaces.inventory`.

This is a migration inventory, not an isolation certificate. A workspace column alone does not prove access enforcement.

| Table | Intended ownership | Current ownership column | Required convention |
|---|---|---|---|
| `affiliations` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `agent_thread_owners` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `alert_sends` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `alerts` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `api_tokens` | Deployment / identity | None | Explicit platform operation; session workspace is a preference, not authorization |
| `audiences` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `audit_log` | Deployment + workspace scopes | `workspace_id` | Explicit scope discriminator and workspace attribution; no implicit global aggregation |
| `auth_sessions` | Deployment / identity | `workspace_id` | Explicit platform operation; session workspace is a preference, not authorization |
| `background_tasks` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `block_cache` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `budget_events` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `budgets` | Deployment + workspace scopes | `workspace_id` | Explicit scope discriminator and workspace attribution; no implicit global aggregation |
| `channels` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `chat_events` | Child of chat_turns | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `chat_messages` | Child of conversations | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `chat_turns` | Child of conversations | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `claims` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `compliance_tombstones` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `config_objects` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `connection_streams` | Child of connections | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `connections` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `connector_runs` | Child of connections | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `contributor_scores` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `conversations` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `corrections` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `coverage_gaps` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `dataset_releases` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `dead_letters` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `debates` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `decision_log` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `delivery_intents` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `digest_runs` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `document_chunks` | Child of knowledge_items | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `eval_runs` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `evidence` | Workspace + explicit visibility | `workspace_id` | Separate shared published content from creator-private drafts/material |
| `experiment_cards` | Child of workflow run + insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `extractions` | Child of workflow run + story | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `features` | Child of workflow run | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `feedback` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `follow_ups` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `frozen_alerts` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `fundamentals` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `gold_labels` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `holdings_13f` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `identities` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `insight_drafts` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `insight_ledger` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `insight_publishers` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `insights` | Child of workflow run + story | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `item_embeddings` | Child of items | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `item_stages` | Child of workflow run | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `items` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `job_idempotency` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `kg_edges` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `kg_nodes` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `knowledge_items` | Workspace + explicit visibility | `workspace_id` | Separate shared published content from creator-private drafts/material |
| `lab_compute_contracts` | Child of workflow run + insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `lab_kpis` | Child of workflow run + insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `llm_batches` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `llm_cache` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `llm_calls` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `llm_held_calls` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `login_codes` | Deployment / identity | None | Explicit platform operation; session workspace is a preference, not authorization |
| `model_benchmarks` | Child of workflow run + insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `notification_receipts` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `notifications` | Workspace + explicit visibility | `workspace_id` | Separate shared published content from creator-private drafts/material |
| `oauth_states` | Deployment / identity | None | Explicit platform operation; session workspace is a preference, not authorization |
| `operation_approvals` | Workspace + explicit visibility | `workspace_id` | Separate shared published content from creator-private drafts/material |
| `ops_heartbeats` | Deployment / identity | None | Explicit platform operation; session workspace is a preference, not authorization |
| `outbox` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `pack_heads` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `pack_releases` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `platform_alerts` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `price_bars` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `products` | Child of workflow run | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `push_deliveries` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `raw_items` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `read_cursors` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `register_candidates` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `register_changelog` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `register_membership` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `repair_requests` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `resolution_judgements` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `resolution_queue` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `schedule_runs` | Child of schedules | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `schedules` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `scorecards` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `source_cursors` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `source_revisions` | Child of items | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `source_snapshots` | Child of items | `workspace_id` | Required scoped parent relationship; enforce same-workspace joins |
| `spend_reservations` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `step_runs` | Child of workflow run | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `stories` | Child of workflow run | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `story_items` | Child of story | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `story_timeline` | Child of workflow run + story | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `suppression_log` | Child of workflow run | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `task_notifications` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `thread_activity` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `thread_messages` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `trials` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `users` | Deployment / identity | None | Explicit platform operation; session workspace is a preference, not authorization |
| `watchlists` | Private within workspace | `workspace_id` | Workspace + owner check for reads, writes, workers and indirect references |
| `websub_subscriptions` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `why_flagged` | Child of insight | `workspace_id` | Workspace and private parent visibility, including direct IDs, aggregates and writes |
| `workflow_runs` | Workspace-shared | `workspace_id` | Workspace ownership for reads/writes, stable keys, replay, caching and background processing |
| `workspace_config_revisions` | Workspace directory/settings | `workspace_id` | Explicit membership and role checks; directory listing is identity-scoped |
| `workspace_members` | Workspace directory/settings | `workspace_id` | Explicit membership and role checks; directory listing is identity-scoped |
| `workspaces` | Workspace directory/settings | `id` (workspace identity) | Explicit membership and role checks; directory listing is identity-scoped |

ORM tables inventoried: **108**.

## Non-ORM state and execution paths

| Store/path | Required ownership |
|---|---|
| LangGraph checkpoints, checkpoint blobs and writes | Workspace + thread owner; guard every checkpoint read/resume |
| LangGraph key/value store and agent memory | Workspace namespace + explicit shared/private visibility; private entries also require user |
| Procrastinate jobs and deferred wakeups | Persist workspace, actor, permissions and pinned configuration; revalidate before execution/delivery |
| Blob store, virtual files and sandbox mounts | Workspace-qualified authorization; private material also requires owner; no symlink bypass |
| In-memory caches, browser stores and model caches | Workspace + configuration revision; owner scope for private inputs/results |
| Outgoing webhooks, email and notification streams | Destination and subscription ownership; no private provenance in shared payloads |
| Raw SQL, CLI scripts, imports, backup/restore and maintenance | Explicit target workspace or separately authorized deployment operation |

