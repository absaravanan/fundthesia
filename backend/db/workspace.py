"""Database safeguards for models already migrated to explicit workspace ownership.

This does not claim isolation for unmigrated tables or raw SQL. Sessions pin their
scope so their identity map cannot be reused under another workspace or person.
"""
from sqlalchemy import Column, ForeignKey, String, Table, and_, event, inspect, or_, select
from sqlalchemy.orm import Session, with_loader_criteria
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import BindParameter, ClauseElement, Null, TextClause

from infra.workspace import current_scope, workspace_id


class WorkspaceScopeError(PermissionError):
    pass


class WorkspaceOwned:
    workspace_id = Column(String, ForeignKey("workspaces.id"), nullable=False, default=workspace_id, index=True)


class WorkspaceKeyed(WorkspaceOwned):
    """Workspace-local natural keys may be reused independently by other funds."""
    workspace_id = Column(String, ForeignKey("workspaces.id"), primary_key=True, default=workspace_id, index=True)


class PrivateResource:
    visibility = Column(String, nullable=False, default="workspace")
    owner_id = Column(String, nullable=True, index=True)


class WorkspaceSession(Session):
    def __init__(self, *args, **kwargs):
        # CLI/service callers may import just one model module. Register the
        # workspace FK target before SQLAlchemy sorts tables during a flush.
        import db.workspace_models  # noqa: F401
        super().__init__(*args, **kwargs)
        self.workspace_scope = current_scope()

    def check_scope(self):
        if self.workspace_scope != current_scope():
            raise WorkspaceScopeError("database session belongs to another workspace or user")

    def get(self, entity, ident, **kwargs):
        self.check_scope()
        mapper = inspect(entity)
        if issubclass(mapper.class_, WorkspaceOwned) and any(c.name == "workspace_id" for c in mapper.primary_key):
            if isinstance(ident, dict):
                ident = dict(ident)
                ident.setdefault("workspace_id", self.workspace_scope.workspace_id)
            elif isinstance(ident, tuple) and len(ident) == len(mapper.primary_key):
                ident = dict(zip((c.name for c in mapper.primary_key), ident))
            else:
                columns = [c.name for c in mapper.primary_key if c.name != "workspace_id"]
                values = ident if isinstance(ident, tuple) else (ident,)
                ident = {**dict(zip(columns, values)), "workspace_id": self.workspace_scope.workspace_id}
            if ident.get("workspace_id") != self.workspace_scope.workspace_id:
                return None
        result = super().get(entity, ident, **kwargs)
        if getattr(result, "__measurement__", False):
            from db.measurements import readable
            if not readable(result.analysis_key):
                return None
        if isinstance(result, WorkspaceOwned) and result.workspace_id != self.workspace_scope.workspace_id:
            return None
        if getattr(result, "__audit_visibility__", False) and self.workspace_scope.user_id is not None and result.owner_id not in (None, self.workspace_scope.user_id):
            return None
        if getattr(result, "__targeted_user__", False) and result.user_id not in (None, self.workspace_scope.user_id):
            return None
        private_actor = getattr(result, "__private_actor_column__", None)
        if private_actor and self.workspace_scope.user_id is not None and getattr(result, private_actor) != self.workspace_scope.user_id:
            return None
        optional_actor = getattr(result, "__optional_actor_column__", None)
        if optional_actor and getattr(result, optional_actor) not in (None, self.workspace_scope.user_id):
            return None
        if getattr(result, "__private_background_workflow__", False) or getattr(result, "__workflow_parent_column__", None):
            from db.workflow_privacy import workflow_parent_allowed
            if not workflow_parent_allowed(self, result):
                return None
        if getattr(result, "__insight_parent_column__", None):
            from db.workflow_privacy import insight_parent_allowed
            if not insight_parent_allowed(self, result):
                return None
        if getattr(result, "__story_parent_column__", None):
            from db.workflow_privacy import story_parent_allowed
            if not story_parent_allowed(self, result):
                return None
        if getattr(mapper.class_, "__private_chat_child__", False) and result is not None:
            if not _chat_parent_allowed(self, result):
                return None
        if isinstance(result, PrivateResource) and result.visibility == "private" and result.owner_id != self.workspace_scope.user_id:
            if getattr(result, "__participant_shared__", False) and result.recipient_id == self.workspace_scope.user_id:
                return result
            if not getattr(result, "__reviewable__", False) or not (result.status == "submitted" or (result.status == "published" and result.reviewed_by == self.workspace_scope.user_id)):
                return None
            from db.session_models import WorkspaceMember
            reviewer = self.scalar(select(WorkspaceMember.id).where(WorkspaceMember.workspace_id == self.workspace_scope.workspace_id,
                                   WorkspaceMember.user_id == self.workspace_scope.user_id, WorkspaceMember.role.in_(("operator", "admin"))))
            if reviewer is None:
                return None
        return result


@event.listens_for(WorkspaceSession, "do_orm_execute")
def scoped_queries(state):
    session = state.session
    session.check_scope()
    ws, actor = session.workspace_scope.workspace_id, session.workspace_scope.user_id
    from db.base import Base
    from db.knowledge_models import DocumentChunk, KnowledgeItem
    owned = {m.local_table.name: m.class_ for m in Base.registry.mappers if issubclass(m.class_, WorkspaceOwned)}
    owned_tables = {m.__table__ for m in owned.values()}
    statement = state.statement
    if isinstance(statement, TextClause):
        import re
        names = "|".join(t.name for t in owned_tables)
        if re.search(r"\b(?:" + names + r")\b", statement.text, re.IGNORECASE):
            raise WorkspaceScopeError("owned resources require a scoped ORM operation")
    if not state.is_orm_statement and any(node in owned_tables for node in visitors.iterate(statement) if isinstance(node, Table)):
        raise WorkspaceScopeError("owned resources require a scoped ORM operation")
    if state.is_select and state.is_orm_statement:
        represented = {mapper.class_ for mapper in state.all_mappers}
        nodes = list(visitors.iterate(statement))
        represented.update(mapper.class_ for node in nodes
                           if (mapper := getattr(node, "_annotations", {}).get("parentmapper")) is not None)
        # A SELECT can be classified as ORM merely by including User while
        # projecting an unannotated private Core table beside it. Loader criteria
        # cannot protect that table; every owned table needs its own ORM mapper.
        if any(owned[node.name] not in represented for node in nodes if isinstance(node, Table) and node.name in owned):
            raise WorkspaceScopeError("owned resources require a scoped ORM operation")
    table = getattr(statement, "table", None)
    table_name = getattr(table, "name", None)
    if table_name == "evidence" and state.is_update:
        raise WorkspaceScopeError("content-addressed evidence is immutable; create a new record")
    measurement = table_name in owned and getattr(owned[table_name], "__measurement__", False)
    if measurement and (state.is_insert or state.is_update):
        from db.measurements import validate_inputs, write_key
        from infra.workspace import CURRENT_WORKFLOW_RUN
        if getattr(statement, "_multi_values", ()):
            raise WorkspaceScopeError("measurement writes require individual validated records")
        raw_values = {getattr(k, "name", k): v for k, v in (getattr(statement, "_values", None) or {}).items()}
        for name in ("source_ev", "insight_id", "run_id", "analysis_key"):
            value = raw_values.get(name)
            if value is not None and not isinstance(value, (BindParameter, Null)):
                raise WorkspaceScopeError("measurement provenance requires literal validated references")
        values = {k: getattr(v, "value", None) for k, v in raw_values.items()}
        if "analysis_key" in values and values["analysis_key"] != write_key():
            raise WorkspaceScopeError("measurement scope comes from the executing workflow")
        if state.is_insert:
            run = values.get("run_id") or CURRENT_WORKFLOW_RUN.get()
            statement = statement.values(analysis_key=write_key(), run_id=run)
        else:
            run = CURRENT_WORKFLOW_RUN.get()
            statement = statement.where(table.c.analysis_key == write_key())
        validate_inputs(session, source_ev=values.get("source_ev"), insight_id=values.get("insight_id"), run_id=run)
        state.statement = statement
    if state.is_insert and table_name in owned:
        multi = getattr(statement, "_multi_values", ())
        if not getattr(owned[table_name], "__workspace_bulk__", False) or state.parameters:
            raise WorkspaceScopeError("owned resources must be inserted through the scoped unit of work")
        if multi:
            if not issubclass(owned[table_name], WorkspaceKeyed):
                raise WorkspaceScopeError("multi-row inserts require workspace-local keys")
            rows = []
            for group in multi:
                for row in group:
                    if not isinstance(row, dict):
                        raise WorkspaceScopeError("bulk insert requires named columns")
                    row = {getattr(k, "name", k): v for k, v in row.items()}
                    if row.get("workspace_id", ws) != ws:
                        raise WorkspaceScopeError("bulk insert belongs to another workspace")
                    actor_column = getattr(owned[table_name], "__private_actor_column__", None)
                    if actor_column and actor is not None and row.get(actor_column, actor) != actor:
                        raise WorkspaceScopeError("private state belongs to another user")
                    rows.append({**row, "workspace_id": ws})
            statement = statement._generate()
            statement._multi_values = ()
            statement = statement.values(rows)
        values = getattr(statement, "_values", None) or {}
        if getattr(owned[table_name], "__private_task_child__", False):
            from db.background_models import BackgroundTask
            task_id = next((getattr(v, "value", None) for k, v in values.items() if getattr(k, "name", k) == "task_id"), None)
            if not task_id or session.get(BackgroundTask, task_id) is None:
                raise WorkspaceScopeError("task output belongs to another workspace or user")
        actor_column = getattr(owned[table_name], "__private_actor_column__", None)
        for key, value in values.items():
            if getattr(key, "name", str(key)) == "workspace_id" and getattr(value, "value", None) != ws:
                raise WorkspaceScopeError("insert belongs to another workspace")
            if actor_column and actor is not None and getattr(key, "name", str(key)) == actor_column and getattr(value, "value", None) != actor:
                raise WorkspaceScopeError("private state belongs to another user")
        if not multi:
            statement = statement.values(workspace_id=ws)
        if getattr(owned[table_name], "__private_execution__", False):
            for key in values:
                if getattr(key, "name", str(key)) in {"owner_id", "visibility"}:
                    raise WorkspaceScopeError("execution cache ownership comes from trusted context")
            statement = statement.values(visibility="private" if actor else "workspace", owner_id=actor)
        conflict = getattr(statement, "_post_values_clause", None)
        if conflict is not None:
            import copy
            conflict = copy.copy(conflict)
            # A local natural-key upsert must use the composite workspace key.
            if issubclass(owned[table_name], WorkspaceKeyed) and conflict.inferred_target_elements:
                columns = list(conflict.inferred_target_elements)
                if not any(getattr(c, "name", c) == "workspace_id" for c in columns):
                    conflict.inferred_target_elements = [table.c.workspace_id, *columns]
                if measurement and not any(getattr(c, "name", c) == "analysis_key" for c in columns):
                    conflict.inferred_target_elements = [*conflict.inferred_target_elements, table.c.analysis_key]
            statement._post_values_clause = conflict
        if conflict is not None and hasattr(conflict, "update_whereclause"):
            updates = conflict.update_values_to_set
            keys = updates.keys() if hasattr(updates, "keys") else (k for k, _ in updates)
            if any(getattr(k, "name", str(k)) in {"workspace_id", "owner_id", "visibility", "analysis_key", getattr(owned[table_name], "__workflow_parent_column__", None), getattr(owned[table_name], "__insight_parent_column__", None)} for k in keys):
                raise WorkspaceScopeError("upsert cannot change ownership")
            conflict.update_whereclause = and_(conflict.update_whereclause, table.c.workspace_id == ws) if conflict.update_whereclause is not None else table.c.workspace_id == ws
            if actor_column and actor is not None:
                conflict.update_whereclause = and_(conflict.update_whereclause, table.c[actor_column] == actor)
            if measurement:
                for key, value in (updates.items() if hasattr(updates, "items") else updates):
                    if getattr(key, "name", str(key)) == "source_ev":
                        if isinstance(value, ClauseElement) and not isinstance(value, (BindParameter, Null)):
                            raise WorkspaceScopeError("measurement provenance requires literal validated references")
                        validate_inputs(session, source_ev=getattr(value, "value", value), run_id=run)
                from db.measurements import write_key
                conflict.update_whereclause = and_(conflict.update_whereclause, table.c.analysis_key == write_key())
        state.statement = statement
    if state.is_update and table_name in owned:
        changed = {getattr(k, "name", str(k)) for k in (getattr(statement, "_values", None) or {})}
        if changed & {getattr(owned[table_name], "__workflow_parent_column__", None), getattr(owned[table_name], "__insight_parent_column__", None), getattr(owned[table_name], "__story_parent_column__", None)}:
            raise WorkspaceScopeError("derived resource parent cannot change")
        if getattr(owned[table_name], "__private_background_workflow__", False) and changed & {"params", "trigger", "triggered_by"}:
            raise WorkspaceScopeError("workflow parameters and ownership require a validated resource update")
        if changed & {"workspace_id", "visibility", "owner_id", "analysis_key", getattr(owned[table_name], "__private_actor_column__", None)}:
            raise WorkspaceScopeError("ownership and sharing require an explicit resource operation")
        if getattr(owned[table_name], "__optional_actor_column__", None) in changed:
            raise WorkspaceScopeError("personal ownership requires an explicit resource operation")
    if state.is_select or state.is_update or state.is_delete:
        state.statement = state.statement.options(
            with_loader_criteria(WorkspaceOwned, lambda cls: cls.workspace_id == ws, include_aliases=True),
        )
        # Privacy predicates are needed for projected, joined and nested ORM
        # entities. Building every model's correlated subqueries for an unrelated
        # config read makes the complete catalog prohibitively expensive.
        present = {mapper.class_ for mapper in state.all_mappers}
        for node in visitors.iterate(statement):
            mapper = getattr(node, "_annotations", {}).get("parentmapper")
            if mapper is not None:
                present.add(mapper.class_)
        for model in owned.values():
            if model not in present:
                continue
            if getattr(model, "__measurement__", False):
                from db.measurements import write_key
                keys = ("shared", write_key()) if state.is_select else (write_key(),)
                state.statement = state.statement.options(with_loader_criteria(model, model.analysis_key.in_(keys), include_aliases=True))
            if getattr(model, "__audit_visibility__", False) and actor is not None:
                state.statement = state.statement.options(with_loader_criteria(model, or_(model.owner_id.is_(None), model.owner_id == actor), include_aliases=True))
            if getattr(model, "__targeted_user__", False):
                state.statement = state.statement.options(with_loader_criteria(model, or_(model.user_id.is_(None), model.user_id == actor), include_aliases=True))
            actor_column = getattr(model, "__private_actor_column__", None)
            if actor_column and actor is not None:
                state.statement = state.statement.options(with_loader_criteria(model, getattr(model, actor_column) == actor, include_aliases=True))
            optional_actor = getattr(model, "__optional_actor_column__", None)
            if optional_actor:
                column = getattr(model, optional_actor)
                state.statement = state.statement.options(with_loader_criteria(model, or_(column.is_(None), column == actor), include_aliases=True))
            if getattr(model, "__private_background_workflow__", False):
                from db.workflow_privacy import allowed_workflow
                state.statement = state.statement.options(with_loader_criteria(model, allowed_workflow(model.id, model.params, model.trigger, model.triggered_by, ws, actor), include_aliases=True))
            parent_column = getattr(model, "__workflow_parent_column__", None)
            if parent_column:
                from db.workflow_privacy import eligible_workflows
                column = getattr(model, parent_column)
                state.statement = state.statement.options(with_loader_criteria(model, or_(column.is_(None), column.in_(eligible_workflows(ws, actor))), include_aliases=True))
            insight_column = getattr(model, "__insight_parent_column__", None)
            if insight_column:
                from db.workflow_privacy import eligible_insights
                column = getattr(model, insight_column)
                state.statement = state.statement.options(with_loader_criteria(model, or_(column.is_(None), column.in_(eligible_insights(ws, actor))), include_aliases=True))
            story_column = getattr(model, "__story_parent_column__", None)
            if story_column:
                from db.workflow_privacy import allowed_story_reference
                state.statement = state.statement.options(with_loader_criteria(model, allowed_story_reference(getattr(model, story_column), ws, actor), include_aliases=True))
            if not issubclass(model, PrivateResource):
                continue
            allowed = or_(model.visibility == "workspace", model.owner_id == actor)
            if getattr(model, "__participant_shared__", False):
                allowed = or_(allowed, model.recipient_id == actor)
            if getattr(model, "__reviewable__", False):
                from db.session_models import WorkspaceMember
                reviewer = select(WorkspaceMember.id).where(WorkspaceMember.workspace_id == ws,
                           WorkspaceMember.user_id == actor, WorkspaceMember.role.in_(("operator", "admin"))).exists()
                allowed = or_(allowed, and_(or_(model.status == "submitted", and_(model.status == "published", model.reviewed_by == actor)), reviewer))
            state.statement = state.statement.options(with_loader_criteria(model, allowed, include_aliases=True))
        # Chunk access inherits the parent's privacy, including direct chunk-ID reads.
        eligible = select(KnowledgeItem.id).where(KnowledgeItem.workspace_id == ws,
                    or_(KnowledgeItem.visibility == "workspace", KnowledgeItem.owner_id == actor))
        state.statement = state.statement.options(with_loader_criteria(
            DocumentChunk, lambda cls: cls.item_id.in_(eligible), include_aliases=True))
        from db.chat_models import ChatEvent, ChatMessage, ChatTurn, Conversation
        chats = select(Conversation.id).where(Conversation.workspace_id == ws)
        if actor is not None:
            chats = chats.where(Conversation.user_id == actor)
        for model in (ChatMessage, ChatTurn):
            state.statement = state.statement.options(with_loader_criteria(model, model.conversation_id.in_(chats), include_aliases=True))
        turns = select(ChatTurn.id).where(ChatTurn.workspace_id == ws, ChatTurn.conversation_id.in_(chats))
        state.statement = state.statement.options(with_loader_criteria(ChatEvent, ChatEvent.turn_id.in_(turns), include_aliases=True))


def _chat_parent_allowed(session, row):
    from db.chat_models import ChatEvent, ChatTurn, Conversation
    if isinstance(row, ChatEvent):
        return session.get(ChatTurn, row.turn_id) is not None
    return session.get(Conversation, row.conversation_id) is not None


@event.listens_for(WorkspaceSession, "before_flush")
def scoped_writes(session, flush_context, instances):
    session.check_scope()
    from infra.workspace import CURRENT_WORKFLOW_PRIVATE, CURRENT_WORKFLOW_RUN
    workflow_run_id, private_run = CURRENT_WORKFLOW_RUN.get(), CURRENT_WORKFLOW_PRIVATE.get()
    ws, actor = session.workspace_scope.workspace_id, session.workspace_scope.user_id
    for row in session.new | session.dirty | session.deleted:
        if getattr(row, "__tablename__", None) == "evidence" and row not in session.deleted:
            from db.data_models import Evidence
            if row in session.dirty and session.is_modified(row, include_collections=True):
                raise WorkspaceScopeError("content-addressed evidence is immutable; create a new record")
            if row.visibility != "private":
                for identifier in row.inputs or []:
                    parent = session.get(Evidence, identifier) or next((item for item in session.new if isinstance(item, Evidence) and item.id == identifier), None)
                    if parent is not None and parent.visibility == "private":
                        raise WorkspaceScopeError("private evidence cannot become shared through lineage")
        if getattr(row, "__tablename__", None) == "insights" and row not in session.deleted:
            from db.data_models import Evidence
            from db.insight_models import Story
            from db.workflow_privacy import workflow_is_private
            story = session.get(Story, row.story_id) if row.story_id else None
            private_output = private_run or workflow_is_private(session, row.run_id) or (story is not None and workflow_is_private(session, story.run_id))
            if not private_output:
                for identifier in row.evidence_ids or []:
                    evidence = session.get(Evidence, identifier)
                    if evidence is not None and evidence.visibility == "private":
                        raise WorkspaceScopeError("private evidence requires selected-insight publication")
        if getattr(row, "__measurement__", False):
            from db.measurements import validate_inputs, write_key
            key = write_key()
            if row in session.new and row.analysis_key is None:
                row.analysis_key = key
            if row.analysis_key != key or inspect(row).attrs.analysis_key.history.deleted:
                raise WorkspaceScopeError("personal measurements cannot overwrite shared panels or change scope")
            if row in session.new and row.run_id is None:
                row.run_id = workflow_run_id
            validate_inputs(session, source_ev=getattr(row, "source_ev", None), insight_id=getattr(row, "insight_id", None), run_id=row.run_id)
        canonical = getattr(row, "id", None) in session.info.get("canonical_publications", set())
        parent_column = getattr(row, "__workflow_parent_column__", None)
        if workflow_run_id and row in session.new and parent_column and getattr(row, parent_column) is None and not canonical:
            setattr(row, parent_column, workflow_run_id)
            if hasattr(row, "pack") and row.pack is None:
                from db.workflow_models import WorkflowRun
                parent = session.get(WorkflowRun, workflow_run_id)
                if parent is not None:
                    row.pack = parent.preset.split("/", 1)[0]
        if private_run and not canonical and parent_column and getattr(row, "__tablename__", None) in {"stories", "insights", "extractions", "suppression_log"}:
            from db.workflow_privacy import workflow_is_private
            parent_id = getattr(row, parent_column)
            if row not in session.new and not workflow_is_private(session, parent_id):
                raise WorkspaceScopeError("private research cannot mutate shared analysis")
            if row in session.new and hasattr(row, "namespace") and not (row.namespace or "").startswith("replay:"):
                from db.types import sha256
                row.namespace = f"private:{getattr(row, 'pack', None) or 'research'}:{sha256([ws, actor])[:20]}"
        optional_actor = getattr(row, "__optional_actor_column__", None)
        if optional_actor:
            if private_run and row in session.new and getattr(row, optional_actor) is None:
                setattr(row, optional_actor, actor)
            owner = getattr(row, optional_actor)
            previous = inspect(row).attrs[optional_actor].history.deleted
            if owner not in (None, actor) or any(old is not None and old != owner for old in previous):
                raise WorkspaceScopeError("personal resource ownership cannot change")
        if getattr(row, "__private_background_workflow__", False):
            from db.background_models import BackgroundTask
            reference = (row.params or {}).get("background_task_id")
            if reference:
                task = session.get(BackgroundTask, reference)
                if task is None or actor is None or task.user_id != actor:
                    raise WorkspaceScopeError("workflow belongs to another task owner")
            for previous in inspect(row).attrs.params.history.deleted:
                if (previous or {}).get("background_task_id") and (previous or {}).get("background_task_id") != reference:
                    raise WorkspaceScopeError("private workflow ownership cannot change")
            for column in ("trigger", "triggered_by"):
                if inspect(row).attrs[column].history.deleted:
                    raise WorkspaceScopeError("workflow ownership cannot change")
        if getattr(row, "__workflow_parent_column__", None):
            from db.workflow_privacy import workflow_parent_allowed
            run_id = getattr(row, row.__workflow_parent_column__)
            previous_runs = inspect(row).attrs[row.__workflow_parent_column__].history.deleted
            if previous_runs and getattr(row, "__tablename__", None) != "item_stages":
                raise WorkspaceScopeError("derived resource parent cannot change")
            if previous_runs:
                from db.workflow_privacy import workflow_is_private
                if any(workflow_is_private(session, old) != workflow_is_private(session, run_id) for old in previous_runs):
                    raise WorkspaceScopeError("private workflow output cannot change its sharing scope")
            pending_parent = any(getattr(p, "__private_background_workflow__", False) and p.id == run_id for p in session.new)
            if not pending_parent and not workflow_parent_allowed(session, row):
                raise WorkspaceScopeError("workflow output belongs to another workspace or user")
        if getattr(row, "__insight_parent_column__", None):
            from db.workflow_privacy import insight_parent_allowed
            insight_id = getattr(row, row.__insight_parent_column__)
            if inspect(row).attrs[row.__insight_parent_column__].history.deleted:
                raise WorkspaceScopeError("derived resource parent cannot change")
            if not insight_parent_allowed(session, row):
                from db.insight_models import Insight
                if not any(isinstance(p, Insight) and p.id == insight_id for p in session.new):
                    raise WorkspaceScopeError("insight output belongs to another workspace or user")
            if private_run and insight_id not in session.info.get("canonical_publications", set()):
                from db.insight_models import Insight
                from db.workflow_privacy import workflow_is_private
                parent = session.get(Insight, insight_id) if insight_id else None
                personal = (optional_actor and getattr(row, optional_actor) == actor) or (
                    isinstance(row, PrivateResource) and row.visibility == "private" and row.owner_id in (None, actor))
                if parent is not None and not workflow_is_private(session, parent.run_id) and not personal:
                    raise WorkspaceScopeError("private research cannot write shared insight metadata")
        if getattr(row, "__story_parent_column__", None):
            from db.workflow_privacy import story_parent_allowed
            if inspect(row).attrs[row.__story_parent_column__].history.deleted:
                raise WorkspaceScopeError("derived resource parent cannot change")
            if not story_parent_allowed(session, row):
                raise WorkspaceScopeError("story output belongs to another workspace or user")
        if getattr(row, "__private_task_child__", False):
            from db.background_models import BackgroundTask
            if session.get(BackgroundTask, row.task_id) is None:
                raise WorkspaceScopeError("task output belongs to another workspace or user")
        if getattr(row, "__private_chat_child__", False) and not _chat_parent_allowed(session, row):
            raise WorkspaceScopeError("chat content belongs to another workspace or user")
        actor_column = getattr(row, "__private_actor_column__", None)
        if actor_column and actor is not None:
            if getattr(row, actor_column) != actor or any(v != actor for v in inspect(row).attrs[actor_column].history.deleted):
                raise WorkspaceScopeError("private state belongs to another user")
        if row in session.new and (getattr(row, "__private_execution__", False) or (
                getattr(row, "__private_run_policy__", False) and row.scope == "run")):
            if row.visibility is None:
                row.visibility = "private" if actor else "workspace"
            if row.visibility != ("private" if actor else "workspace"):
                raise WorkspaceScopeError("execution material cannot change its sharing scope")
        if isinstance(row, WorkspaceOwned):
            history = inspect(row).attrs.workspace_id.history
            if history.deleted and any(old != ws for old in history.deleted):
                raise WorkspaceScopeError("workspace ownership cannot change")
            if row in session.new and row.workspace_id is None:
                row.workspace_id = ws
            directory_audit = getattr(row, "__audit_visibility__", False) and row in session.new and row.id in session.info.get("directory_audits", set())
            if row.workspace_id != ws and not directory_audit:
                raise WorkspaceScopeError("resource belongs to another workspace")
        if isinstance(row, PrivateResource):
            if row.visibility == "private":
                if row in session.new and row.owner_id is None:
                    row.owner_id = actor
                review = getattr(row, "__reviewable__", False) and row.id in session.info.get("review_publications", set())
                if not actor or (row.owner_id != actor and not review):
                    raise WorkspaceScopeError("private resource belongs to another user")
            before = inspect(row).attrs.visibility.history.deleted
            if before and before[0] == "private" and row.visibility != "private":
                if row.id not in session.info.get("explicit_knowledge_shares", set()):
                    raise WorkspaceScopeError("private material requires an explicit sharing action")
            owners = inspect(row).attrs.owner_id.history.deleted
            if owners and owners[0] is not None and owners[0] != actor:
                raise WorkspaceScopeError("private resource ownership cannot change")
