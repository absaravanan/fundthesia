"""Thread goals (/goal): one goal per conversation thread, worked toward across agent turns."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = '0061_agent_goals'
down_revision = '0060_comparison_fx'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('agent_goals',
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column('thread_id', sa.String(), nullable=False),
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=True),
        sa.Column('agent_id', sa.String(), nullable=True),
        sa.Column('objective', sa.Text(), nullable=False),
        sa.Column('done_when', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('checks', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('status', sa.String(), nullable=False, server_default='active'),
        sa.Column('set_by', sa.String(), nullable=False, server_default='user'),
        sa.Column('max_turns', sa.Integer(), nullable=False, server_default='6'),
        sa.Column('budget_usd', sa.Float(), nullable=False, server_default='3.0'),
        sa.Column('turns_used', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('spent_usd', sa.Float(), nullable=False, server_default='0'),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('stop_reason', sa.Text(), nullable=True),
        sa.Column('blocker', postgresql.JSONB(), nullable=True),
        sa.Column('idle_streak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('failure_streak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('progress', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.Column('plan', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('thread_id', 'workspace_id'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id']),
        sa.CheckConstraint("status in ('active', 'paused', 'complete', 'blocked', 'abandoned', 'budget_exhausted', 'stopped')",
                           name='agent_goal_status'))
    op.create_index('ix_agent_goals_workspace_id', 'agent_goals', ['workspace_id'])
    op.create_index('ix_agent_goals_user_id', 'agent_goals', ['user_id'])
    op.create_index('ix_agent_goals_status', 'agent_goals', ['status'])
    op.create_index('ix_agent_goals_id', 'agent_goals', ['id'])


def downgrade():
    op.drop_table('agent_goals')
