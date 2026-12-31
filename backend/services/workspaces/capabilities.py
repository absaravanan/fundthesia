"""Supported optional surfaces; hiding navigation alone never disables an API."""
import re

PATHS = {
    "entities": ("/intel/entities", "/intel/labs", "/intel/people"), "reports": ("/intel/reports",), "watch": ("/intel/watch", "/intel/investments/monitors", "/intel/investments/occurrences", "/intel/investments/event-observations"),
    "chat": ("/intel/ask", "/conversations"), "portfolio": ("/intel/book", "/intel/portfolio", "/intel/investments"),
    "benchmarking": ("/intel/radar",), "theses": ("/intel/theses",),
    "quality": ("/system/quality", "/admin/evals"), "feed": ("/intel/feed",),
}


def archived_read(path, method):
    if method not in ("GET", "HEAD"):
        return False
    path = re.sub(r"^/api/workspaces/[^/]+", "", path).removeprefix("/api")
    if path.startswith("/conversations"):
        return bool(re.fullmatch(r"/conversations(?:/[^/]+)?", path))
    if path.endswith("/events"):
        return False
    prefixes = ("/intel/feed", "/intel/insights", "/intel/drafts", "/intel/evidence", "/intel/search", "/intel/reports", "/intel/notes",
                "/intel/book", "/intel/portfolio", "/intel/investments", "/intel/radar", "/intel/entities", "/intel/labs", "/intel/people", "/intel/theses", "/intel/watch", "/intel/signals",
                "/system/runs", "/system/tasks", "/system/register", "/system/config", "/system/agents", "/system/auth", "/notifications", "/admin/usage", "/admin/knowledge", "/console")
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


def path_capability(path):
    path = re.sub(r"^/api/workspaces/[^/]+", "", path)
    path = path.removeprefix("/api")
    matches = [(len(prefix), capability) for capability, prefixes in PATHS.items()
               for prefix in prefixes if path == prefix or path.startswith(prefix + "/")]
    return max(matches)[1] if matches else None


def require_path(settings, path):
    from fastapi import HTTPException
    capability = path_capability(path)
    enabled = {view["capability"] for view in settings["views"] if view["enabled"]}
    if capability and capability not in enabled:
        raise HTTPException(404, "workspace capability is disabled")


def require_tool(capability):
    if capability is None:
        return
    from db.base import SessionLocal
    from services.agents_v2.policy import Denied
    from services.workspaces import WorkspaceError
    from services.workspaces.runtime import resolved_settings

    with SessionLocal() as db:
        try:
            # A retained pin cannot restore a capability disabled since enqueue;
            # a newly enabled current revision cannot expand an older operation.
            for pinned in (True, False):
                settings = resolved_settings(db, pinned=pinned, allow_archived=True)
                enabled = {view["capability"] for view in settings["views"] if view["enabled"]}
                if capability not in enabled:
                    raise Denied("workspace capability is disabled")
        except WorkspaceError as exc:
            raise Denied("workspace capability configuration is unavailable") from exc
