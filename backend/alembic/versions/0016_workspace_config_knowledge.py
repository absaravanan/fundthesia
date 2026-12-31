"""Workspace-owned domain configuration and shared/private document storage."""
import sqlalchemy as sa
from alembic import op

revision = "0016_config_knowledge"
down_revision = "0015_member_grants"
branch_labels = depends_on = None

TABLES = ("config_objects", "pack_releases", "pack_heads", "knowledge_items", "document_chunks")


def upgrade():
    bind = op.get_bind()
    for table in TABLES:
        op.add_column(table, sa.Column("workspace_id", sa.String(), nullable=True))
        bind.execute(sa.text(f"update {table} set workspace_id = 'frontier'"))
        op.alter_column(table, "workspace_id", nullable=False)
        op.create_foreign_key(f"fk_{table}_workspace", table, "workspaces", ["workspace_id"], ["id"])
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
    op.drop_constraint("uq_config_version", "config_objects", type_="unique")
    op.create_unique_constraint("uq_config_version", "config_objects", ["workspace_id", "pack", "kind", "key", "version"])
    op.drop_index("idx_config_active", table_name="config_objects")
    op.create_index("idx_config_active", "config_objects", ["workspace_id", "pack", "kind", "status"])
    op.create_unique_constraint("uq_pack_release_workspace_id", "pack_releases", ["workspace_id", "id"])
    op.create_foreign_key("fk_pack_release_parent_workspace", "pack_releases", "pack_releases", ["workspace_id", "parent_id"], ["workspace_id", "id"])
    op.drop_constraint("pack_heads_pkey", "pack_heads", type_="primary")
    op.create_primary_key("pack_heads_pkey", "pack_heads", ["pack", "workspace_id"])
    op.create_foreign_key("fk_pack_head_release_workspace", "pack_heads", "pack_releases", ["workspace_id", "release_id"], ["workspace_id", "id"])
    op.add_column("knowledge_items", sa.Column("visibility", sa.String(), nullable=False, server_default="workspace"))
    op.add_column("knowledge_items", sa.Column("owner_id", sa.String(), nullable=True))
    op.alter_column("knowledge_items", "visibility", server_default=None)
    op.create_index("ix_knowledge_items_owner_id", "knowledge_items", ["owner_id"])
    op.create_check_constraint("ck_knowledge_visibility", "knowledge_items", "visibility in ('workspace', 'private') and (visibility <> 'private' or owner_id is not null)")
    op.create_unique_constraint("uq_knowledge_workspace_id", "knowledge_items", ["workspace_id", "id"])
    op.drop_constraint("document_chunks_item_id_fkey", "document_chunks", type_="foreignkey")
    op.create_foreign_key("fk_chunk_parent_workspace", "document_chunks", "knowledge_items", ["workspace_id", "item_id"], ["workspace_id", "id"], ondelete="CASCADE")


def downgrade():
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text(f"select 1 from {table} where workspace_id <> 'frontier' limit 1")).first():
            raise RuntimeError("Cannot remove domain ownership while another workspace has data")
    if bind.execute(sa.text("select 1 from knowledge_items where visibility = 'private' limit 1")).first():
        raise RuntimeError("Cannot remove private document protection while private material exists")
    op.drop_constraint("fk_chunk_parent_workspace", "document_chunks", type_="foreignkey")
    op.create_foreign_key("document_chunks_item_id_fkey", "document_chunks", "knowledge_items", ["item_id"], ["id"], ondelete="CASCADE")
    op.drop_constraint("uq_knowledge_workspace_id", "knowledge_items", type_="unique")
    op.drop_constraint("ck_knowledge_visibility", "knowledge_items", type_="check")
    op.drop_index("ix_knowledge_items_owner_id", table_name="knowledge_items")
    op.drop_column("knowledge_items", "owner_id")
    op.drop_column("knowledge_items", "visibility")
    op.drop_constraint("fk_pack_head_release_workspace", "pack_heads", type_="foreignkey")
    op.drop_constraint("pack_heads_pkey", "pack_heads", type_="primary")
    op.create_primary_key("pack_heads_pkey", "pack_heads", ["pack"])
    op.drop_constraint("fk_pack_release_parent_workspace", "pack_releases", type_="foreignkey")
    op.drop_constraint("uq_pack_release_workspace_id", "pack_releases", type_="unique")
    op.drop_constraint("uq_config_version", "config_objects", type_="unique")
    op.create_unique_constraint("uq_config_version", "config_objects", ["pack", "kind", "key", "version"])
    op.drop_index("idx_config_active", table_name="config_objects")
    op.create_index("idx_config_active", "config_objects", ["pack", "kind", "status"])
    for table in reversed(TABLES):
        op.drop_index(f"ix_{table}_workspace_id", table_name=table)
        op.drop_constraint(f"fk_{table}_workspace", table, type_="foreignkey")
        op.drop_column(table, "workspace_id")
