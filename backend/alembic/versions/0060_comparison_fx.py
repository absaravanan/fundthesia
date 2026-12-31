"""Retain explicit cited FX selections as separate immutable comparisons."""
import sqlalchemy as sa

from alembic import op

revision = '0060_comparison_fx'
down_revision = '0059_event_receipts'
branch_labels = None
depends_on = None


def upgrade():
    table = 'investment_expectation_comparisons'
    old = [item['name'] for item in sa.inspect(op.get_bind()).get_unique_constraints(table)
           if set(item['column_names']) == {'workspace_id', 'owner_id', 'observation_id', 'expectation_id'}]
    if len(old) != 1:
        raise RuntimeError('Expected one original observation/expectation comparison identity constraint')
    op.add_column(table, sa.Column('conversion_hash', sa.String(64), nullable=False, server_default=''))
    op.drop_constraint(old[0], table, type_='unique')
    op.create_unique_constraint('uq_investment_comparison_fx', table,
        ['workspace_id', 'owner_id', 'observation_id', 'expectation_id', 'conversion_hash'])
    op.create_check_constraint('investment_comparison_fx_shape', table,
        "(conversion_hash = '' AND (result->'fx_conversion' IS NULL OR jsonb_typeof(result->'fx_conversion') = 'null')) "
        "OR (conversion_hash ~ '^[0-9a-f]{64}$' AND COALESCE(jsonb_typeof(result->'fx_conversion') = 'object', false))")


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM investment_expectation_comparisons WHERE conversion_hash <> '') THEN
            RAISE EXCEPTION 'Cannot discard retained FX comparison selections';
        END IF;
    END $$""")
    table = 'investment_expectation_comparisons'
    op.drop_constraint('investment_comparison_fx_shape', table, type_='check')
    op.drop_constraint('uq_investment_comparison_fx', table, type_='unique')
    op.create_unique_constraint('investment_expectation_compar_workspace_id_owner_id_observa_key', table,
        ['workspace_id', 'owner_id', 'observation_id', 'expectation_id'])
    op.drop_column(table, 'conversion_hash')
