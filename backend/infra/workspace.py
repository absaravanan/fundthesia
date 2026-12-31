"""Immutable request/job scope, propagated by contextvars across async tasks.

Legacy internal entrypoints default to the migrated Frontier workspace until their
CLI/job contracts are upgraded. HTTP callers never get membership from this value;
request authorization is performed independently at the API boundary.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkspaceAuthority:
    role: str
    read_only: bool
    audiences: tuple[str, ...]
    scopes: tuple[str, ...]

    @classmethod
    def for_principal(cls, principal):
        return cls(principal.role, principal.read_only, tuple(principal.audiences), tuple(principal.scopes))


@dataclass(frozen=True)
class WorkspaceScope:
    workspace_id: str = "frontier"
    user_id: str | None = None
    configuration_revision: int | None = None
    config_pins: tuple[tuple[str, int], ...] | None = None
    authority: WorkspaceAuthority | None = None


CURRENT_SCOPE = ContextVar("fundthesia_workspace", default=WorkspaceScope())  # noqa: B039 - frozen value
CURRENT_WORKFLOW_RUN = ContextVar("fundthesia_workflow_run", default=None)
CURRENT_WORKFLOW_PRIVATE = ContextVar("fundthesia_workflow_private", default=False)


def current_scope() -> WorkspaceScope:
    return CURRENT_SCOPE.get()


def workspace_id() -> str:
    return current_scope().workspace_id


@contextmanager
def workspace_scope(workspace: str, user_id: str | None = None, *, configuration_revision: int | None = None,
                    config_pins: tuple[tuple[str, int], ...] | None = None,
                    authority: WorkspaceAuthority | None = None):
    if not workspace:
        raise ValueError("workspace identity is required")
    previous = current_scope()
    if previous.workspace_id == workspace:
        configuration_revision = configuration_revision if configuration_revision is not None else previous.configuration_revision
        config_pins = config_pins if config_pins is not None else previous.config_pins
        if previous.user_id == user_id and authority is None:
            authority = previous.authority
    token = CURRENT_SCOPE.set(WorkspaceScope(workspace, user_id, configuration_revision, config_pins, authority))
    try:
        yield CURRENT_SCOPE.get()
    finally:
        CURRENT_SCOPE.reset(token)


def principal_scoped(fn):
    """Bind service entrypoints to their explicit principal, including worker calls."""
    import functools
    import inspect

    signature = inspect.signature(fn)

    @functools.wraps(fn)
    async def wrapped(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        explicit_principal = "principal" in bound.arguments
        bound.apply_defaults()
        principal = bound.arguments.get("principal")
        scope = current_scope()
        from services.auth import SYSTEM, bound_principal
        from services.auth.service import SERVICE_USER_ID, execution_principal, in_service_context
        if principal is not None and (not explicit_principal or principal is SYSTEM) and (scope.user_id or scope.workspace_id != "frontier"):
            principal = execution_principal()
            bound.arguments["principal"] = principal
        if principal is None:
            from dataclasses import replace

            ctx = bound.arguments["ctx"]
            principal = bound_principal(ctx.principal)
            bound.arguments["ctx"] = replace(ctx, principal=principal)
        else:
            principal = bound_principal(principal)
            bound.arguments["principal"] = principal
        if principal.user_id == SERVICE_USER_ID and (not in_service_context() or principal.workspace_id != scope.workspace_id):
            raise PermissionError("workspace automation requires trusted context")
        with workspace_scope(principal.workspace_id, principal.user_id, authority=WorkspaceAuthority.for_principal(principal)):
            return await fn(*bound.args, **bound.kwargs)
    return wrapped
