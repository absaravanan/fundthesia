"""Retain explicit expectation intervals without inventing point values."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = '0056_expectation_ranges'
down_revision = '0055_legacy_follow_up_adapter'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('investment_expectation_revisions', sa.Column('expected_range', postgresql.JSONB(none_as_null=True), nullable=True))
    op.create_check_constraint('investment_expectation_range', 'investment_expectation_revisions',
        "expected_range IS NULL OR (jsonb_typeof(expected_range) = 'object' AND jsonb_typeof(expected_range->'lower') = 'string' AND jsonb_typeof(expected_range->'upper') = 'string' AND expected_range->>'lower' IS NOT NULL AND expected_range->>'upper' IS NOT NULL AND abs((expected_range->>'lower')::numeric) < 1000000000000000000 AND abs((expected_range->>'upper')::numeric) < 1000000000000000000 AND round((expected_range->>'lower')::numeric, 12) = (expected_range->>'lower')::numeric AND round((expected_range->>'upper')::numeric, 12) = (expected_range->>'upper')::numeric AND (expected_range->>'lower')::numeric <= value AND value <= (expected_range->>'upper')::numeric)")


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM investment_expectation_revisions WHERE expected_range IS NOT NULL) THEN
          RAISE EXCEPTION 'Cannot discard retained expectation ranges';
        END IF;
    END $$""")
    op.drop_constraint('investment_expectation_range', 'investment_expectation_revisions', type_='check')
    op.drop_column('investment_expectation_revisions', 'expected_range')
