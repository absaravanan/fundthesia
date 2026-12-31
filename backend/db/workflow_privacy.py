"""Private task ownership follows runs and their derived records, including legacy links.

Use Core aliases in these predicates: the task's own ORM visibility filter must
not hide another owner's task and accidentally make its run look shared.
"""
from sqlalchemy import and_, false, or_, select


def allowed_workflow(run_id, params, trigger, triggered_by, workspace, actor):
    from db.background_models import BackgroundTask

    task = BackgroundTask.__table__.alias()
    reference = params["background_task_id"].astext
    linked = and_(task.c.workspace_id == workspace,
                  or_(task.c.id == reference, and_(reference.is_(None), task.c.workflow_run_id == run_id)))
    any_task = select(task.c.id).where(linked).exists()
    owned = and_(select(task.c.id).where(linked, task.c.user_id == actor).exists(),
                 ~select(task.c.id).where(linked, task.c.user_id.is_distinct_from(actor)).exists()) if actor is not None else false()
    agent_owner = or_(triggered_by == f"user:{actor}", triggered_by.endswith(f"@user:{actor}", autoescape=True)) if actor is not None else false()
    # Agent-launched workflows are personal even when no background-task row was
    # created (workflow_run tools) or a legacy task link has been removed.
    agent_allowed = and_(trigger == "agent", agent_owner)
    shared = and_(trigger != "agent", reference.is_(None), ~any_task)
    # A deleted/missing referenced task never turns private output into shared output.
    return or_(shared, and_(reference.is_(None), ~any_task, agent_allowed), owned)


def eligible_workflows(workspace, actor):
    from db.workflow_models import WorkflowRun

    run = WorkflowRun.__table__.alias()
    return select(run.c.id).where(run.c.workspace_id == workspace,
                                 allowed_workflow(run.c.id, run.c.params, run.c.trigger, run.c.triggered_by, workspace, actor))


def workflow_parent_allowed(session, row):
    from db.workflow_models import WorkflowRun

    is_run = getattr(row, "__private_background_workflow__", False)
    column = getattr(row, "__workflow_parent_column__", None)
    run_id = row.id if is_run else getattr(row, column, None) if column else None
    if not run_id:
        return True
    # This also checks an identity-map hit; ORM loader criteria alone do not.
    return session.scalar(select(WorkflowRun.id).where(WorkflowRun.id == run_id)) is not None


def workflow_is_private(session, run_id):
    from db.background_models import BackgroundTask
    from db.workflow_models import WorkflowRun

    run = session.get(WorkflowRun, run_id) if run_id else None
    return bool(run and (run.trigger == "agent" or (run.params or {}).get("background_task_id")
                         or session.scalar(select(BackgroundTask.id).where(BackgroundTask.workflow_run_id == run_id).limit(1))))


def eligible_insights(workspace, actor):
    from db.insight_models import Insight
    insight = Insight.__table__.alias()
    return select(insight.c.id).where(insight.c.workspace_id == workspace,
        or_(insight.c.run_id.is_(None), insight.c.run_id.in_(eligible_workflows(workspace, actor))),
        allowed_story_reference(insight.c.story_id, workspace, actor))


def insight_parent_allowed(session, row):
    from db.insight_models import Insight
    insight_id = getattr(row, row.__insight_parent_column__)
    if insight_id is None:
        return True
    return session.scalar(select(Insight.id).where(Insight.id == insight_id)) is not None


def allowed_story_reference(story_id, workspace, actor):
    from db.insight_models import Story
    story = Story.__table__.alias()
    reference = and_(story.c.workspace_id == workspace, story.c.id == story_id)
    # Historical records may predate story materialization. Existing private
    # parents can never be bypassed by selecting the child directly.
    return or_(~select(story.c.id).where(reference).exists(),
               select(story.c.id).where(reference, or_(story.c.run_id.is_(None), story.c.run_id.in_(eligible_workflows(workspace, actor)))).exists())


def story_parent_allowed(session, row):
    from infra.workspace import current_scope
    session.check_scope()
    scope = current_scope()
    story_id = getattr(row, row.__story_parent_column__)
    return session.connection().execute(select(allowed_story_reference(story_id, scope.workspace_id, scope.user_id))).scalar_one()
