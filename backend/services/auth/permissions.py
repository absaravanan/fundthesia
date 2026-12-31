"""Console RBAC adapter for existing Frontier roles and reviewer tokens."""
from fastapi import Depends, HTTPException

from services.auth import Principal, current_principal

READ = {"console:access", "console:view_agents", "console:view_tools", "console:view_knowledge",
        "console:view_requests", "console:view_schedules", "console:view_evals", "console:view_connectors"}
MANAGE = {"console:manage_agents", "console:manage_tools", "console:manage_knowledge",
          "console:manage_schedules", "console:manage_connectors", "console:manage_feedback"}


def permissions(p: Principal) -> set[str]:
    result = set(p.scopes) if p.scopes else set(READ)
    if p.at_least("operator") and not p.read_only:
        result |= MANAGE
    if p.role == "admin" and not p.read_only:
        result.add("console:manage_users")
    if p.role == "admin":
        if not p.scopes or "console:view_usage" in p.scopes:
            result.add("console:view_usage")
        if not p.read_only and (not p.scopes or "console:manage_usage" in p.scopes):
            result.add("console:manage_usage")
    else:
        result -= {"console:view_usage", "console:manage_usage"}
    if p.read_only:
        result -= MANAGE | {"console:manage_users", "console:manage_usage"}
    return result


def permission(name: str):
    def check(p: Principal = Depends(current_principal)):
        if name not in permissions(p):
            raise HTTPException(403, f"requires permission {name}")
        return p
    return check
