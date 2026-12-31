"""Dead-man (REVIEW_V4 R6). Two halves:

* ``ping``: the worker pings HEARTBEAT_URL every tick; the EXTERNAL service alerts when pings stop (catches a dead
  worker, which an in-process watchdog cannot).
* ``beat`` / ``findings``: the same tick also records a local beat in ``ops_heartbeats``. ``check_dead_man`` runs
  OUTSIDE the worker (``cli ops-check`` from host cron, or the API process) and alerts ops when the last worker
  beat is older than ``DEADMAN_AFTER_MIN``. With no beat ever recorded nothing fires (fresh install).
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

DEADMAN_AFTER_MIN = int(os.getenv("DEADMAN_AFTER_MIN", "15"))


def ping(status: str = "ok") -> bool:
    url = os.getenv("HEARTBEAT_URL")
    if not url:
        return False
    try:
        return httpx.get(url if status == "ok" else f"{url.rstrip('/')}/fail", timeout=5).status_code < 300
    except httpx.HTTPError:
        return False


def beat(db, source: str = "worker", now: datetime | None = None, **detail: Any) -> None:
    from db.eval_models import Heartbeat

    now = now or datetime.now(timezone.utc)
    row = db.get(Heartbeat, source)
    if row is None:
        db.add(Heartbeat(source=source, beat_at=now, detail=detail))
    else:
        row.beat_at, row.detail = now, detail
    db.flush()


def findings(db, now: datetime) -> list[dict[str, Any]]:
    from sqlalchemy import select

    from db.eval_models import Heartbeat

    out = []
    for h in db.execute(select(Heartbeat)).scalars():
        if now - h.beat_at > timedelta(minutes=DEADMAN_AFTER_MIN):
            out.append({"rule": "dead_man", "target": h.source, "detail": f"{h.source} last beat {h.beat_at}"})
    return out


def check_dead_man(now: datetime | None = None) -> dict[str, Any]:
    from db.base import SessionLocal
    from infra.notifications import notify

    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        found = findings(db, now)
        for f in found:
            notify(f"[ops] dead_man: {f['target']}", f["detail"], kind="failure", severity="critical", audience="ops",
                   source_kind="dead_man", dedupe_key=f"deadman:{f['target']}:{now.date()}:{now.hour}", db=db)
        db.commit()
    return {"findings": found}
