"""First-boot and every-boot setup: demo principals, hard budget caps, pack import (seed → config_objects)."""

from __future__ import annotations

import logging
from typing import Any

from db.base import SessionLocal

logger = logging.getLogger(__name__)


def bootstrap(*, import_packs: bool = True) -> dict[str, Any]:
    import settings
    from services.auth import ensure_demo_users
    from services.config.import_export import import_all
    from services.llm.budget import ensure_hard_budgets

    out: dict[str, Any] = {}
    with SessionLocal() as db:
        ensure_demo_users(db)
        ensure_hard_budgets(db)
        if import_packs:
            out["packs"] = import_all(db, settings.PACKS_DIR, settings.GLOBAL_CONFIG_DIR)
        db.commit()
    logger.info("bootstrap: %s", out)
    return out
