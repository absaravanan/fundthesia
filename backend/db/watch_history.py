"""Database-maintained watch snapshots, including bulk scheduler updates."""
from sqlalchemy import DDL, event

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


def install(table):
    event.listen(table, "after_create", DDL(HISTORY_DDL).execute_if(dialect="postgresql"))
