"""First-class workspaces, scoped memberships, private conversations and settings.

No live ingest or external delivery is started by this migration.
"""
import hashlib
import json

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0013_workspaces"
down_revision = "0012_ather_sessions"
branch_labels = depends_on = None

# Frozen seed; do not import application settings into migration history.
FRONTIER_SETTINGS = {'schema_version': 1, 'audiences': [{'id': 'investment', 'name': 'Investment', 'description': 'Holdings, exposure and theses'}, {'id': 'ai_team', 'name': 'AI team', 'description': 'Adoption, trials and technical implications'}, {'id': 'ops', 'name': 'Operations', 'description': ''}, {'id': 'preview', 'name': 'Preview', 'description': ''}], 'default_audience': 'investment', 'entity_types': [{'id': 'lab', 'name': 'Lab', 'plural': 'Labs', 'fields': {}}, {'id': 'model', 'name': 'Model', 'plural': 'Models', 'fields': {}}, {'id': 'person', 'name': 'Person', 'plural': 'People', 'fields': {}}], 'views': [{'capability': 'feed', 'label': 'Overview', 'enabled': True}, {'capability': 'portfolio', 'label': 'Book', 'enabled': True}, {'capability': 'benchmarking', 'label': 'Radar', 'enabled': True}, {'capability': 'theses', 'label': 'Theses', 'enabled': True}, {'capability': 'labs', 'label': 'Labs', 'enabled': True}, {'capability': 'reports', 'label': 'Reports', 'enabled': True}, {'capability': 'watch', 'label': 'Watch', 'enabled': True}, {'capability': 'chat', 'label': 'Chat', 'enabled': True}, {'capability': 'quality', 'label': 'Quality', 'enabled': True}], 'landing_capability': 'feed', 'publication': {'verification': 'required', 'review_required': False, 'scheduled_publication': True}, 'operations': {'monthly_budget_usd': None, 'retention_days': None}}


def upgrade():
    bind = op.get_bind()
    unexpected = bind.execute(sa.text("select workspace_id from workspace_members where workspace_id <> 'frontier' union select workspace_id from auth_sessions where workspace_id <> 'frontier'")).first()
    if unexpected:
        raise RuntimeError("Classify existing non-Frontier workspace IDs before workspace migration")
    op.create_table("workspaces",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("slug", sa.String(), nullable=False, unique=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("creation_key", sa.String(), nullable=True),
        sa.Column("creation_hash", sa.String(), nullable=True),
        sa.Column("active_revision", sa.Integer(), nullable=False),
        sa.Column("runtime_ready", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint("status in ('active', 'archived')", name="ck_workspace_status"),
        sa.UniqueConstraint("created_by", "creation_key", name="uq_workspace_creation"))
    op.create_table("workspace_config_revisions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("based_on", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("body", postgresql.JSONB(), nullable=False),
        sa.Column("body_hash", sa.String(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("change_note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("activated_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("activated_by", sa.String(), nullable=True),
        sa.UniqueConstraint("workspace_id", "version", name="uq_workspace_config_version"))
    op.create_index("ix_workspace_config_revisions_workspace_id", "workspace_config_revisions", ["workspace_id"])
    bind.execute(sa.text("insert into workspaces (id, slug, name, description, status, created_by, active_revision, runtime_ready, created_at, updated_at) values ('frontier', 'frontier-labs', 'Frontier Labs', '', 'active', 'migration', 1, true, now(), now())"))
    canonical = json.dumps(FRONTIER_SETTINGS, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    bind.execute(sa.text("""insert into workspace_config_revisions
        (id, workspace_id, version, based_on, schema_version, body, body_hash, created_by, change_note, created_at, activated_at, activated_by)
        values ('wcfg_frontier_initial', 'frontier', 1, 0, 1, cast(:body as jsonb), :hash, 'migration', 'Preserve existing Frontier setup', now(), now(), 'migration')"""),
        {"body": canonical, "hash": hashlib.sha256(canonical.encode()).hexdigest()})
    op.add_column("workspace_members", sa.Column("role", sa.String(), nullable=True))
    bind.execute(sa.text("update workspace_members m set role = u.role from users u where u.user_id = m.user_id"))
    # Preserve users with actual legacy access. Accounts without memberships or
    # active credentials are not granted a workspace merely because they exist.
    bind.execute(sa.text("""insert into workspace_members (id, workspace_id, user_id, permissions, role)
        select 'member_legacy_' || u.user_id, 'frontier', u.user_id, '[]'::jsonb, u.role from users u
        where (exists (select 1 from api_tokens t where t.user_id = u.user_id and t.revoked_at is null)
          or exists (select 1 from auth_sessions s where s.user_id = u.user_id and s.revoked_at is null and s.expires_at > now()))
          and not exists (select 1 from workspace_members m where m.workspace_id = 'frontier' and m.user_id = u.user_id)"""))
    op.alter_column("workspace_members", "role", nullable=False)
    op.create_foreign_key("fk_workspace_members_workspace", "workspace_members", "workspaces", ["workspace_id"], ["id"])
    op.alter_column("auth_sessions", "workspace_id", nullable=True)
    op.create_foreign_key("fk_auth_sessions_workspace", "auth_sessions", "workspaces", ["workspace_id"], ["id"])
    op.add_column("conversations", sa.Column("workspace_id", sa.String(), nullable=True))
    bind.execute(sa.text("update conversations set workspace_id = 'frontier'"))
    op.alter_column("conversations", "workspace_id", nullable=False)
    op.create_foreign_key("fk_conversations_workspace", "conversations", "workspaces", ["workspace_id"], ["id"])
    op.create_index("ix_conversations_workspace_id", "conversations", ["workspace_id"])


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("select id from workspaces where id <> 'frontier' limit 1")).first():
        raise RuntimeError("Cannot downgrade workspace isolation while other workspaces exist")
    op.drop_index("ix_conversations_workspace_id", table_name="conversations")
    op.drop_constraint("fk_conversations_workspace", "conversations", type_="foreignkey")
    op.drop_column("conversations", "workspace_id")
    op.drop_constraint("fk_auth_sessions_workspace", "auth_sessions", type_="foreignkey")
    bind.execute(sa.text("update auth_sessions set workspace_id = 'frontier' where workspace_id is null"))
    op.alter_column("auth_sessions", "workspace_id", nullable=False)
    op.drop_constraint("fk_workspace_members_workspace", "workspace_members", type_="foreignkey")
    op.drop_column("workspace_members", "role")
    op.drop_table("workspace_config_revisions")
    op.drop_table("workspaces")
