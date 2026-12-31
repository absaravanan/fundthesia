"""The system principal used by background runs.

Background runs (schedules, connector syncs, pipeline jobs) act as
``SYSTEM_USER_ID``: they skip per-user credit checks (usage is still metered
under this id, so cost stays visible) and do not create user-visible
conversations.
"""

from __future__ import annotations

import contextvars

SYSTEM_USER_ID = "system"
SYSTEM_USER_EMAIL = "system@frontier-intel.local"

_current_principal: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "fi_background_principal", default=None
)


def is_system_user(user_id: str | None) -> bool:
    return user_id == SYSTEM_USER_ID


def in_background_run() -> bool:
    return _current_principal.get() == SYSTEM_USER_ID


class run_as_system:
    """Context manager marking the current task as a system background run."""

    def __enter__(self):
        self._token = _current_principal.set(SYSTEM_USER_ID)
        return SYSTEM_USER_ID

    def __exit__(self, *exc):
        _current_principal.reset(self._token)
        return False

    async def __aenter__(self):
        return self.__enter__()

    async def __aexit__(self, *exc):
        return self.__exit__(*exc)
