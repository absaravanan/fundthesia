"""Preserve watch state for replay without inventing missing legacy history."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0035_watch_history"
down_revision = "0034_private_measurements"
branch_labels = depends_on = None

HISTORY_DDL = """
CREATE OR REPLACE FUNCTION fundthesia_followup_history() RETURNS trigger AS $$
DECLARE stamp timestamptz;
BEGIN
    stamp := clock_timestamp();
    IF TG_OP = 'INSERT' THEN
        NEW.history := jsonb_build_array(jsonb_build_object('at', stamp,
            'state', to_jsonb(NEW) - 'history'));
    ELSIF (to_jsonb(NEW) - 'history') IS DISTINCT FROM (to_jsonb(OLD) - 'history') THEN
        NEW.history := coalesce(OLD.history, '[]'::jsonb) ||
            jsonb_build_array(jsonb_build_object('at', stamp, 'state', to_jsonb(NEW) - 'history'));
    ELSE
        NEW.history := OLD.history;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS followup_history ON follow_ups;
CREATE TRIGGER followup_history BEFORE INSERT OR UPDATE ON follow_ups
FOR EACH ROW EXECUTE FUNCTION fundthesia_followup_history();
"""


def upgrade():
    op.add_column("follow_ups", sa.Column("history", JSONB(), nullable=False, server_default="[]"))
    # This establishes knowledge at migration time, not at an old created_at.
    op.execute("UPDATE follow_ups f SET history=jsonb_build_array(jsonb_build_object('at', clock_timestamp(), 'state', to_jsonb(f)-'history'))")
    op.execute(HISTORY_DDL)


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM follow_ups WHERE jsonb_array_length(history)>1 LIMIT 1")).first():
        raise RuntimeError("Cannot discard recorded watch changes")
    op.execute("DROP TRIGGER followup_history ON follow_ups")
    op.execute("DROP FUNCTION fundthesia_followup_history()")
    op.drop_column("follow_ups", "history")
