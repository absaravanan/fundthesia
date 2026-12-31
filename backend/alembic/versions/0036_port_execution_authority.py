"""Port native execution/result identities onto the workspace migration head, without legacy backfill."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0036_port_execution_authority"
down_revision = "0035_watch_history"
branch_labels = depends_on = None


def upgrade():
    op.add_column("workflow_runs", sa.Column("execution_attempt", sa.String(), nullable=True))
    op.add_column("llm_batches", sa.Column("result_format", sa.String(), nullable=True))
    for name in ("request_digest", "input_digest", "interface_digest", "response_digest", "parsed_digest"):
        op.add_column("llm_calls", sa.Column(name, sa.String(), nullable=True))
    op.add_column("llm_calls", sa.Column("execution_origin", JSONB(), nullable=True))
    op.execute("""CREATE FUNCTION fundthesia_call_identity_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP <> 'UPDATE' OR to_jsonb(NEW) IS DISTINCT FROM to_jsonb(OLD)
      THEN RAISE EXCEPTION 'original gateway observation cannot be changed or backfilled'; END IF;
      RETURN NEW;
    END; $$""")
    op.execute("CREATE TRIGGER retain_gateway_identity BEFORE UPDATE OR DELETE ON llm_calls FOR EACH ROW EXECUTE FUNCTION fundthesia_call_identity_immutable()")

    op.execute("CREATE TRIGGER retain_gateway_inventory BEFORE TRUNCATE ON llm_calls FOR EACH STATEMENT EXECUTE FUNCTION fundthesia_call_identity_immutable()")

def downgrade():
    raise RuntimeError("retained execution/result identities require an explicit preservation migration")
