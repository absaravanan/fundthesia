"""Retain monitor-specific, versioned investment event consumption receipts."""
import sqlalchemy as sa

from alembic import op

revision = '0059_event_receipts'
down_revision = '0058_event_assumptions'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('investment_event_receipts',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column('owner_id', sa.String(), nullable=True),
        sa.Column('visibility', sa.String(), nullable=False),
        sa.Column('event_id', sa.String(), nullable=False),
        sa.Column('monitor_id', sa.String(), nullable=False),
        sa.Column('consumer_version', sa.String(), nullable=False),
        sa.Column('processed_at', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', 'workspace_id'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id']),
        sa.ForeignKeyConstraint(['workspace_id', 'event_id'], ['investment_domain_events.workspace_id', 'investment_domain_events.id']),
        sa.ForeignKeyConstraint(['workspace_id', 'monitor_id'], ['investment_monitor_definitions.workspace_id', 'investment_monitor_definitions.id']),
        sa.UniqueConstraint('workspace_id', 'event_id', 'monitor_id', 'consumer_version'),
        sa.CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='investment_event_receipt_visibility'))
    op.create_index('ix_investment_event_receipts_workspace_id', 'investment_event_receipts', ['workspace_id'])
    op.create_index('ix_investment_event_receipts_owner_id', 'investment_event_receipts', ['owner_id'])
    op.execute('CREATE TRIGGER immutable_investment_event_receipts BEFORE UPDATE OR DELETE ON investment_event_receipts '
               'FOR EACH ROW EXECUTE FUNCTION immutable_investment_monitor()')


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM investment_event_receipts) THEN
            RAISE EXCEPTION 'Cannot discard retained investment event receipts';
        END IF;
    END $$""")
    op.drop_table('investment_event_receipts')
