"""Workspace-owned source history, shared intelligence and private tool evidence."""
import sqlalchemy as sa
from alembic import op

revision = "0017_source_insights"
down_revision = "0016_config_knowledge"
branch_labels = depends_on = None

INSIGHT_TABLES = (
    "stories", "story_items", "story_timeline", "extractions", "insights", "why_flagged",
    "suppression_log", "alerts", "follow_ups", "insight_ledger", "frozen_alerts",
    "decision_log", "feedback", "corrections", "watchlists", "products", "debates",
)
SOURCE_TABLES = ("connection_streams", "source_cursors", "connector_runs", "raw_items", "items", "source_snapshots")
TABLES = (*INSIGHT_TABLES, *SOURCE_TABLES, "evidence", "source_revisions")


def upgrade():
    bind = op.get_bind()
    bind.execute(sa.text("update connections set workspace_id = 'frontier' where workspace_id is null"))
    op.alter_column("connections", "workspace_id", nullable=False)
    op.create_foreign_key("fk_connections_workspace", "connections", "workspaces", ["workspace_id"], ["id"])
    op.drop_index("ix_connections_slug", table_name="connections")
    op.create_index("ix_connections_slug", "connections", ["slug"])
    op.create_unique_constraint("uq_connection_workspace_slug", "connections", ["workspace_id", "slug"])
    op.create_unique_constraint("uq_connection_workspace_id", "connections", ["workspace_id", "connection_id"])
    for table in TABLES:
        op.add_column(table, sa.Column("workspace_id", sa.String(), nullable=True))
        bind.execute(sa.text(f"update {table} set workspace_id = 'frontier'"))
        op.alter_column(table, "workspace_id", nullable=False)
        op.create_foreign_key(f"fk_{table}_workspace", table, "workspaces", ["workspace_id"], ["id"])
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
    for table in SOURCE_TABLES:
        op.drop_constraint(f"{table}_connection_id_fkey", table, type_="foreignkey")
        op.create_foreign_key(f"fk_{table}_connection_workspace", table, "connections", ["workspace_id", "connection_id"], ["workspace_id", "connection_id"], ondelete="CASCADE")
    op.create_unique_constraint("uq_source_item_workspace_id", "items", ["workspace_id", "item_id"])
    op.drop_constraint("uq_source_revision", "source_revisions", type_="unique")
    op.create_unique_constraint("uq_source_revision", "source_revisions", ["workspace_id", "item_id", "content_digest"])
    op.create_foreign_key("fk_revision_source_workspace", "source_revisions", "items", ["workspace_id", "item_id"], ["workspace_id", "item_id"])
    op.add_column("evidence", sa.Column("visibility", sa.String(), nullable=False, server_default="workspace"))
    op.add_column("evidence", sa.Column("owner_id", sa.String(), nullable=True))
    # Old tool results can contain the caller's private query and working context.
    # Restore an owner when durable chat provenance is available; quarantine any
    # unclassified results rather than making them readable by every member.
    bind.execute(sa.text("""update evidence set visibility = 'private', owner_id = '__unattributed_legacy__'
        where producer like 'tool:%'"""))
    bind.execute(sa.text("""update evidence e set owner_id = c.user_id from chat_messages m
        join conversations c on c.id = m.conversation_id
        where e.producer like 'tool:%' and m.result->>'run_id' = e.run_id and c.workspace_id = e.workspace_id"""))
    op.alter_column("evidence", "visibility", server_default=None)
    op.create_index("ix_evidence_owner_id", "evidence", ["owner_id"])
    op.create_check_constraint("ck_evidence_visibility", "evidence", "visibility in ('workspace', 'private') and (visibility <> 'private' or owner_id is not null)")
    # Some legacy demo/published evidence retains a reference to a source which
    # no longer exists. NOT VALID preserves those immutable records while still
    # rejecting every new invalid reference. Validate fully when no gaps remain.
    op.create_foreign_key("fk_evidence_source_workspace", "evidence", "items", ["workspace_id", "source_item_id"], ["workspace_id", "item_id"], postgresql_not_valid=True)
    missing = bind.execute(sa.text("select count(*) from evidence e where source_item_id is not null and not exists (select 1 from items i where i.workspace_id = e.workspace_id and i.item_id = e.source_item_id)")).scalar_one()
    if not missing:
        bind.execute(sa.text("alter table evidence validate constraint fk_evidence_source_workspace"))
    else:
        bind.execute(sa.text("""insert into coverage_gaps (id, source, subject, reason, kind, created_at)
            values ('gap_migration0017_missing_sources', 'workspace_migration', 'frontier', :reason, 'unavailable', now())"""),
            {"reason": f"{missing} historical evidence records reference unavailable source items. Original evidence is retained; source text cannot be reverified until recovered."})
    for table in ("insight_ledger", "decision_log"):
        op.drop_constraint(f"{table}_pkey", table, type_="primary")
        op.create_primary_key(f"{table}_pkey", table, ["workspace_id", "seq"])
        op.alter_column(table, "seq", server_default=None)
    op.drop_constraint("uq_watchlist", "watchlists", type_="unique")
    op.create_unique_constraint("uq_watchlist", "watchlists", ["workspace_id", "user_id", "name"])


def downgrade():
    bind = op.get_bind()
    for table in ("connections", *TABLES):
        if bind.execute(sa.text(f"select 1 from {table} where workspace_id <> 'frontier' limit 1")).first():
            raise RuntimeError("Cannot remove source/insight ownership while another workspace has data")
    if bind.execute(sa.text("select 1 from evidence where visibility = 'private' limit 1")).first():
        raise RuntimeError("Cannot expose private tool evidence through an older application")
    op.drop_constraint("uq_watchlist", "watchlists", type_="unique")
    op.create_unique_constraint("uq_watchlist", "watchlists", ["user_id", "name"])
    for table in ("insight_ledger", "decision_log"):
        op.drop_constraint(f"{table}_pkey", table, type_="primary")
        op.create_primary_key(f"{table}_pkey", table, ["seq"])
        # The baseline sequence survives the additive migration.
        bind.execute(sa.text(f"select setval('{table}_seq_seq', greatest(coalesce((select max(seq) from {table}), 0) + 1, 1), false)"))
        op.alter_column(table, "seq", server_default=sa.text(f"nextval('{table}_seq_seq'::regclass)"))
    bind.execute(sa.text("delete from coverage_gaps where id = 'gap_migration0017_missing_sources'"))
    op.drop_constraint("fk_evidence_source_workspace", "evidence", type_="foreignkey")
    op.drop_constraint("ck_evidence_visibility", "evidence", type_="check")
    op.drop_index("ix_evidence_owner_id", table_name="evidence")
    op.drop_column("evidence", "owner_id")
    op.drop_column("evidence", "visibility")
    op.drop_constraint("fk_revision_source_workspace", "source_revisions", type_="foreignkey")
    op.drop_constraint("uq_source_revision", "source_revisions", type_="unique")
    op.create_unique_constraint("uq_source_revision", "source_revisions", ["item_id", "content_digest"])
    op.drop_constraint("uq_source_item_workspace_id", "items", type_="unique")
    for table in SOURCE_TABLES:
        op.drop_constraint(f"fk_{table}_connection_workspace", table, type_="foreignkey")
        op.create_foreign_key(f"{table}_connection_id_fkey", table, "connections", ["connection_id"], ["connection_id"], ondelete="CASCADE")
    for table in reversed(TABLES):
        op.drop_index(f"ix_{table}_workspace_id", table_name=table)
        op.drop_constraint(f"fk_{table}_workspace", table, type_="foreignkey")
        op.drop_column(table, "workspace_id")
    op.drop_constraint("uq_connection_workspace_id", "connections", type_="unique")
    op.drop_constraint("uq_connection_workspace_slug", "connections", type_="unique")
    op.drop_index("ix_connections_slug", table_name="connections")
    op.create_index("ix_connections_slug", "connections", ["slug"], unique=True)
    op.drop_constraint("fk_connections_workspace", "connections", type_="foreignkey")
    op.alter_column("connections", "workspace_id", nullable=True)
