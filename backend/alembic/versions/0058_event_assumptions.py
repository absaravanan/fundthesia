"""Retain structured event expectations on immutable thesis assumption revisions."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = '0058_event_assumptions'
down_revision = '0057_workflow_measurements'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('investment_thesis_assumptions', sa.Column('event_expectation', postgresql.JSONB(none_as_null=True), nullable=True))
    op.create_check_constraint('investment_assumption_event', 'investment_thesis_assumptions',
        "event_expectation IS NULL OR (expectation_id IS NULL AND jsonb_typeof(event_expectation) = 'object' AND event_expectation->>'entity_id' IS NOT NULL AND event_expectation->>'event_key' IS NOT NULL AND event_expectation->>'expected_status' IS NOT NULL AND event_expectation->>'expected_status' IN ('announced', 'occurred', 'delayed', 'cancelled') AND event_expectation->>'not_after' IS NOT NULL)")


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM investment_thesis_assumptions WHERE event_expectation IS NOT NULL) THEN
            RAISE EXCEPTION 'Cannot discard retained event assumptions';
        END IF;
    END $$""")
    op.drop_constraint('investment_assumption_event', 'investment_thesis_assumptions', type_='check')
    op.drop_column('investment_thesis_assumptions', 'event_expectation')
