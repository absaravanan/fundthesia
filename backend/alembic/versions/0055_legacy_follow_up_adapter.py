"""Retain selected legacy FollowUp context in accountable research reviews."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = '0055_legacy_follow_up_adapter'
down_revision = '0054_decision_agent_origin'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('investment_research_review_items', sa.Column('legacy_follow_up', postgresql.JSONB(), nullable=True))
    op.create_index('ix_investment_review_legacy_source', 'investment_research_review_items',
        ['workspace_id', sa.text("(legacy_follow_up['source'::text] ->> 'id'::text)"), 'recorded_at'])


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM investment_research_review_items WHERE legacy_follow_up IS NOT NULL) THEN
          RAISE EXCEPTION 'Cannot discard retained legacy FollowUp assignment context';
        END IF;
    END $$""")
    op.drop_index('ix_investment_review_legacy_source', table_name='investment_research_review_items')
    op.drop_column('investment_research_review_items', 'legacy_follow_up')
