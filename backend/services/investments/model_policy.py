"""Template enablement narrows future work; it never grants record access."""
from fastapi import HTTPException

from services.workspaces.runtime import resolved_settings


def require_template(db, template):
    for pinned in (True, False):
        settings = resolved_settings(db, pinned=pinned)
        enabled = (settings.get('investment') or {}).get('enabled_valuation_templates', [])
        if template not in enabled:
            raise HTTPException(409, 'This valuation method is disabled for new work in this workspace')
