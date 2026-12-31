"""Fundamentals sync job: as-filed XBRL facts for every registered issuer with a CIK.

Calls ``features.fundamentals.fetch_company_facts`` (SEC public API, network) and ``load_facts`` (idempotent on
``(cik, concept, period_end, accession)``, so a restatement is a new row from its own filing date).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Node

logger = logging.getLogger(__name__)

ISSUER_KINDS = ("issuer", "instrument", "private_company", "lab", "org")


def registered_issuers(db: Session) -> list[tuple[str, str | None]]:
    """(cik, ticker) for register nodes that carry ``attrs.cik`` (merged nodes skipped, one row per CIK)."""
    out: dict[str, str | None] = {}
    for n in db.execute(select(Node).where(Node.kind.in_(ISSUER_KINDS), Node.redirect_to.is_(None))).scalars():
        cik = str((n.attrs or {}).get("cik") or "").lstrip("0")
        if not cik:
            continue
        tickers = (n.attrs or {}).get("tickers") or ([n.attrs["ticker"]] if (n.attrs or {}).get("ticker") else [])
        out.setdefault(cik, tickers[0] if tickers else None)
    return sorted(out.items())


async def sync_fundamentals(*, fetch: Callable[[str], list[dict[str, Any]]] | None = None,
                            ciks: list[str] | None = None, db_factory: Any = None) -> dict[str, Any]:
    from db.base import SessionLocal
    from services.features.fundamentals import fetch_company_facts, load_facts

    fetch = fetch or fetch_company_facts
    db_factory = db_factory or SessionLocal
    with db_factory() as db:
        issuers = registered_issuers(db)
    if ciks:
        wanted = {c.lstrip("0") for c in ciks}
        issuers = [(c, t) for c, t in issuers if c in wanted] or [(c, None) for c in wanted]
    stats: dict[str, Any] = {"issuers": len(issuers), "facts": 0, "new": 0, "errors": {}}
    for cik, ticker in issuers:
        try:
            facts = await asyncio.to_thread(fetch, cik)
        except Exception as exc:  # noqa: BLE001 - one issuer failing must not stop the sweep
            logger.warning("fundamentals %s: %s", cik, exc)
            stats["errors"][cik] = f"{type(exc).__name__}: {exc}"[:200]
            continue
        with db_factory() as db:
            stats["new"] += load_facts(db, cik=cik, ticker=ticker, facts=facts)
            db.commit()
        stats["facts"] += len(facts)
    return stats
