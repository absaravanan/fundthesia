"""Retain observed scoring history and embedding identities within each workspace."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0037_retained_scoring_history"
down_revision = "0036_port_execution_authority"
branch_labels = depends_on = None


def upgrade():
    op.add_column("item_embeddings", sa.Column("identity", JSONB(), nullable=True))
    op.add_column("stories", sa.Column("embedding_context", JSONB(), nullable=True))
    op.execute("""CREATE FUNCTION fundthesia_scoring_history() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'retained scoring rows cannot be deleted'; END IF;
      IF TG_OP = 'INSERT' THEN
        NEW.history := jsonb_build_array(jsonb_build_object('at', clock_timestamp(), 'state', to_jsonb(NEW)-'history'));
      ELSIF (to_jsonb(NEW)-'history') IS DISTINCT FROM (to_jsonb(OLD)-'history') THEN
        NEW.history := OLD.history || jsonb_build_array(jsonb_build_object('at', clock_timestamp(), 'state', to_jsonb(NEW)-'history'));
      ELSE NEW.history := OLD.history;
      END IF;
      RETURN NEW;
    END; $$""")
    for table in ("kg_nodes", "kg_edges", "insights"):
        op.add_column(table, sa.Column("history", JSONB(), nullable=False, server_default="[]"))
        # Baseline knowledge starts now; no historical availability is invented.
        op.execute(f"UPDATE {table} r SET history=jsonb_build_array(jsonb_build_object('at', clock_timestamp(), 'state', to_jsonb(r)-'history'))")
        op.execute(f"CREATE TRIGGER retain_scoring_history BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION fundthesia_scoring_history()")
    op.execute("""CREATE FUNCTION fundthesia_retained_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION 'retained observation is immutable'; END; $$""")
    for table in ("source_revisions", "evidence", "insight_ledger", "frozen_alerts"):
        op.execute(f"CREATE TRIGGER retain_original_observation BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION fundthesia_retained_immutable()")
        op.execute(f"CREATE TRIGGER retain_original_inventory BEFORE TRUNCATE ON {table} FOR EACH STATEMENT EXECUTE FUNCTION fundthesia_retained_immutable()")


def downgrade():
    raise RuntimeError("retained history requires an explicit preservation migration")
