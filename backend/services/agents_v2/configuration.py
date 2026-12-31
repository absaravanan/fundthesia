"""Keep an agent turn and its resumed checkpoint on one immutable configuration."""
import functools
import inspect

from sqlalchemy import select

from db.base import SessionLocal
from db.config_models import ConfigObject
from db.types import sha256
from db.workspace_models import Workspace, WorkspaceConfigRevision
from infra.workspace import current_scope, workspace_scope
from services.auth.threads import ThreadAccessDenied, authorize_thread
from services.workspaces.runtime import RuntimeSettings, settings_body


def pinned_configuration(*, resume=False):
    def decorate(fn):
        signature = inspect.signature(fn)

        @functools.wraps(fn)
        async def run(*args, **kwargs):
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            from services.agents_v2 import memory
            # A paused agent must not inspect any checkpoint or configuration.
            if resume and memory.is_paused(bound.arguments["agent_id"]):
                return await fn(*bound.args, **bound.kwargs)
            principal = bound.arguments["principal"]
            tid, agent = bound.arguments["thread_id"], bound.arguments["agent_id"]
            with SessionLocal() as db:
                if principal.workspace_id == "frontier":
                    from services.workspaces import ensure_frontier
                    ensure_frontier(db)
                binding = authorize_thread(db, tid, principal, create=not resume)
                workspace = db.get(Workspace, principal.workspace_id)
                if workspace is None or workspace.status != "active":
                    raise ThreadAccessDenied("workspace runtime is unavailable")
                if resume:
                    snapshot = binding.execution
                    if not snapshot:
                        raise ThreadAccessDenied("legacy checkpoint has no verified configuration; start a new conversation")
                    if snapshot.get("agent_id") != agent or (bound.arguments.get("pack") and bound.arguments["pack"] != snapshot.get("pack")):
                        raise ThreadAccessDenied("checkpoint agent configuration does not match")
                    revision = snapshot["configuration_revision"]
                else:
                    revision = current_scope().configuration_revision or workspace.active_revision
                config = db.scalar(select(WorkspaceConfigRevision).where(
                    WorkspaceConfigRevision.workspace_id == workspace.id, WorkspaceConfigRevision.version == revision,
                    WorkspaceConfigRevision.activated_at.is_not(None)))
                if config is None or sha256(config.body) != config.body_hash:
                    raise ThreadAccessDenied("agent configuration is unavailable or changed")
                if resume:
                    if config.body_hash != snapshot.get("configuration_hash"):
                        raise ThreadAccessDenied("checkpoint configuration changed")
                else:
                    pins = dict(current_scope().config_pins) if current_scope().config_pins is not None else {
                        f"{r.pack}/{r.kind}/{r.key}": r.version for r in db.scalars(select(ConfigObject).where(ConfigObject.status == "active"))}
                    pack = bound.arguments.get("pack") or RuntimeSettings.model_validate(settings_body(workspace, config)["runtime"]).default_pack
                    snapshot = {"configuration_revision": revision, "configuration_hash": config.body_hash,
                                "pins": pins, "agent_id": agent, "pack": pack}
                    binding.execution = snapshot
                db.commit()
            bound.arguments["pack"] = snapshot["pack"]
            with workspace_scope(principal.workspace_id, principal.user_id, configuration_revision=revision,
                                 config_pins=tuple(sorted(snapshot["pins"].items()))):
                return await fn(*bound.args, **bound.kwargs)
        return run
    return decorate
