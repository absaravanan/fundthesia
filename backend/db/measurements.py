"""Keep personal calculated panels separate from shared workspace measurements."""
from infra.workspace import CURRENT_WORKFLOW_PRIVATE, CURRENT_WORKFLOW_RUN, current_scope


def write_key():
    scope = current_scope()
    if CURRENT_WORKFLOW_PRIVATE.get():
        if not scope.user_id or not CURRENT_WORKFLOW_RUN.get():
            raise PermissionError("private measurements require an owned workflow")
        return "private:" + scope.user_id + ":" + CURRENT_WORKFLOW_RUN.get()
    return "shared"


def readable(key):
    return key == "shared" or (CURRENT_WORKFLOW_PRIVATE.get() and key == write_key())


def validate_inputs(session, *, source_ev=None, insight_id=None, run_id=None):
    from db.data_models import Evidence
    from db.insight_models import Insight, Story
    from db.workflow_models import WorkflowRun
    from db.workflow_privacy import workflow_is_private
    from db.workspace import WorkspaceScopeError
    if source_ev:
        evidence = session.get(Evidence, source_ev) or next((row for row in session.new if isinstance(row, Evidence) and row.id == source_ev), None)
        if evidence is None:
            raise WorkspaceScopeError("measurement evidence is unavailable")
        if evidence.visibility == "private" and write_key() == "shared":
            raise WorkspaceScopeError("private evidence cannot become a shared measurement")
    if insight_id:
        insight = session.get(Insight, insight_id) or next((row for row in session.new if isinstance(row, Insight) and row.id == insight_id), None)
        if insight is None:
            raise WorkspaceScopeError("measurement insight is unavailable")
        story = session.get(Story, insight.story_id)
        private = workflow_is_private(session, insight.run_id) or (story is not None and workflow_is_private(session, story.run_id))
        if private and write_key() == "shared":
            raise WorkspaceScopeError("private insight cannot become a shared measurement")
    if run_id:
        if session.get(WorkflowRun, run_id) is None:
            raise WorkspaceScopeError("measurement workflow is unavailable")
        if workflow_is_private(session, run_id) and write_key() == "shared":
            raise WorkspaceScopeError("private workflow cannot become a shared measurement")
    if CURRENT_WORKFLOW_PRIVATE.get() and run_id != CURRENT_WORKFLOW_RUN.get():
        raise WorkspaceScopeError("personal measurements belong to the executing private workflow")
