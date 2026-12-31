"""Keep private workflow story metadata within its parent boundary."""
import sqlalchemy as sa

from alembic import op

revision = "0030_story_workflow"
down_revision = "0029_watch_rearm"
branch_labels = depends_on = None


def upgrade():
    op.add_column("stories", sa.Column("run_id", sa.String(), nullable=True))
    op.create_index("ix_stories_run_id", "stories", ["run_id"])
    # A story can legitimately predate several runs. Bind historical stories
    # only when all analysis references are personal. Never guess an owner for
    # a story used by conflicting/unknown personal principals.
    op.execute("""WITH refs AS (
        SELECT workspace_id, story_id, run_id FROM insights
        UNION ALL SELECT workspace_id, story_id, run_id FROM extractions
    ), classified AS (
        SELECT x.*, r.id AS actual_run,
            (r.trigger='agent' OR r.params->>'background_task_id' IS NOT NULL OR EXISTS(
                SELECT 1 FROM background_tasks t WHERE t.workspace_id=x.workspace_id AND t.workflow_run_id=r.id)) AS personal,
            CASE WHEN EXISTS(SELECT 1 FROM background_tasks t WHERE t.workspace_id=x.workspace_id
                AND (t.id=r.params->>'background_task_id' OR t.workflow_run_id=r.id))
            THEN (SELECT CASE WHEN count(DISTINCT t.user_id)=1 AND count(t.user_id)=count(*) THEN min(t.user_id) END
                  FROM background_tasks t WHERE t.workspace_id=x.workspace_id
                  AND (t.id=r.params->>'background_task_id' OR t.workflow_run_id=r.id))
            WHEN r.triggered_by LIKE 'user:%' THEN substring(r.triggered_by from 6)
            WHEN r.triggered_by LIKE '%@user:%' THEN substring(r.triggered_by from '@user:(.*)$') END AS owner
        FROM refs x LEFT JOIN workflow_runs r ON r.workspace_id=x.workspace_id AND r.id=x.run_id
    ), bindings AS (
        SELECT workspace_id, story_id,
            CASE WHEN count(DISTINCT owner)=1 AND count(owner)=count(*) THEN min(actual_run)
                 ELSE '__legacy_ambiguous_private__' END AS run_id
        FROM classified GROUP BY workspace_id,story_id HAVING bool_and(coalesce(personal,false))
    ) UPDATE stories s SET run_id=b.run_id FROM bindings b
      WHERE s.workspace_id=b.workspace_id AND s.id=b.story_id""")
    op.execute("""INSERT INTO coverage_gaps (workspace_id,id,source,reason,kind,created_at)
        SELECT DISTINCT workspace_id,'gap_migration0030_story_privacy','migration:0030',
        'Historical private story ownership is ambiguous; records are retained and quarantined for ownership review.',
        'unavailable',CURRENT_TIMESTAMP FROM stories WHERE run_id='__legacy_ambiguous_private__'
        ON CONFLICT DO NOTHING""")


def downgrade():
    if op.get_bind().execute(sa.text("""SELECT 1 FROM stories s WHERE s.run_id IS NOT NULL AND (
        NOT EXISTS(SELECT 1 FROM workflow_runs r WHERE r.workspace_id=s.workspace_id AND r.id=s.run_id)
        OR EXISTS(SELECT 1 FROM workflow_runs r WHERE r.workspace_id=s.workspace_id AND r.id=s.run_id
            AND (r.trigger='agent' OR r.params->>'background_task_id' IS NOT NULL))
        OR EXISTS(SELECT 1 FROM background_tasks t WHERE t.workspace_id=s.workspace_id AND t.workflow_run_id=s.run_id)) LIMIT 1""")).first():
        raise RuntimeError("Cannot discard private story ownership while personal story records exist")
    op.execute("DELETE FROM coverage_gaps WHERE id='gap_migration0030_story_privacy'")
    op.drop_index("ix_stories_run_id", table_name="stories")
    op.drop_column("stories", "run_id")
