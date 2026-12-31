# Using Fundthesia workspaces

A workspace holds shared settings, entities, sources, published insights and reports. Members all read the same active configuration. Each member's chats, uploads, unpublished drafts, memory, watches and notification state stay personal. Administrators do not automatically gain access to another member's private research.

## Set up a use case

1. Open **Manage workspaces**, create a workspace, then open **Workspace settings**.
2. Name its audiences and entity types; define typed entity fields. Select supported views and a default assistant. Use optional fund or technical modules only when relevant.
3. Save a shared settings draft, review it and publish. Catalog settings provide versioned agents, prompts, sources, insight types, rules and workflows, with checks and history. Restore prior content by saving it as a new draft.
4. Add permitted source connections and credentials in encrypted connection settings. New workspaces inherit neither Frontier data nor credentials. Source collection and schedules are explicit operations.
5. Start workspace research after reviewing the active configuration. This opens research routes; it does not start ingestion, publish an insight or send a notification.

Stable audience and entity-type identifiers preserve saved records. Rename their display labels when needed; removal is blocked when saved data still references the identifier. Historical outputs keep their saved content and execution configuration. Changes in another tab prompt a reload before further writes and preserve unsaved editors.

## Share a finding

Research privately in chat. Select **Publish insight**, choose and edit the finding, inspect its evidence and preview what members will see. Explicitly consent to sharing eligible supporting evidence. Verification and any required independent review must pass. Only the selected insight is published; its source conversation and other private analysis stay private.

Published records have canonical IDs, attribution and revision history. Members can link a duplicate to the existing finding, propose a correction or retract a published record with an explanation. Deleting a source chat does not remove a published insight.

Scheduled monitoring may publish shared findings only under the workspace's active publication policy. When automatic publication is disabled or review is required, automation prepares candidates for review. Notifications use configured workspace destinations and canonical shared content.

## Optional technical configuration

Administrators may add `rules/stack_profile` and `rules/theme_map` in the selected workspace catalog. Their `table` bodies configure model comparison/stack metadata and theme-to-instrument mappings. Checked publication uses the same catalog lifecycle. New workspaces have empty profiles until configured. The migrated Frontier workspace retains its legacy profiles for compatibility.

## Maintenance

CLI commands require an explicit target and authority:

```bash
cd backend
uv run python -m services.cli --workspace WORKSPACE_ID --user MEMBER_ID coverage
uv run python -m services.cli --workspace WORKSPACE_ID --service ops-check
```

`--service` is an explicit local maintenance identity. Human commands use current workspace grants; configuration imports, purge and retention changes require an administrator. Archived workspaces retain authorized historical reads and block new research and writes.

The local Git repository is `fundthesia`. No hosted remote is configured. Add the new repository URL when you create it. Preserve existing database/volume identities during deployment; see [LOCAL_PREVIEW.md](LOCAL_PREVIEW.md) and [WORKSPACE_IMPLEMENTATION_STATUS.md](WORKSPACE_IMPLEMENTATION_STATUS.md).
