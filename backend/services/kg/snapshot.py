"""Frozen register snapshot (review improvement): ``pack export`` writes the evaluated register so a
fresh clone imports the same register the evals ran on, instead of re-running the register agent."""

from __future__ import annotations

import gzip
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.kg_models import (
    Affiliation,
    Channel,
    Claim,
    Edge,
    Identity,
    Node,
    RegisterChangelog,
    RegisterMembership,
    ResolutionJudgement,
)
from infra.workspace import workspace_id

TABLES = [Node, RegisterMembership, Edge, Affiliation, Identity, Channel, Claim, ResolutionJudgement,
          RegisterChangelog]


def _row(obj: Any) -> dict[str, Any]:
    out = {}
    for c in obj.__table__.columns:
        v = getattr(obj, c.name)
        out[c.name] = v.isoformat() if isinstance(v, datetime) else v
    return out


def export_snapshot(db: Session, path: Path) -> dict[str, int]:
    data = {}
    for model in TABLES:
        data[model.__tablename__] = [_row(r) for r in db.execute(select(model)).scalars()]
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump({"format": 2, "workspace_id": workspace_id(), "tables": data}, fh, default=str)
    return {k: len(v) for k, v in data.items()}


def import_snapshot(db: Session, path: Path, *, force: bool = False) -> dict[str, int]:
    if not force and db.execute(select(func.count()).select_from(Node)).scalar_one():
        raise RuntimeError("register is not empty; pass force=True to import over it")
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)
    if payload.get("workspace_id", workspace_id()) != workspace_id():
        raise ValueError("snapshot belongs to another workspace")
    # Check the entire archive before any merge; forged row ownership must not
    # leave partially imported data in the caller's transaction.
    for rows in payload["tables"].values():
        if any(r.get("workspace_id", workspace_id()) != workspace_id() for r in rows):
            raise ValueError("snapshot contains another workspace's rows")
    from services.workflow.clock import parse_dt

    stats = {}
    for model in TABLES:
        rows = payload["tables"].get(model.__tablename__, [])
        cols = {c.name: c for c in model.__table__.columns}
        for r in rows:
            vals = {"workspace_id": workspace_id()}
            for k, v in r.items():
                if k not in cols:
                    continue
                if v is not None and cols[k].type.__class__.__name__ == "TIMESTAMP":
                    v = parse_dt(v)
                vals[k] = v
            db.merge(model(**vals))
        stats[model.__tablename__] = len(rows)
        db.flush()
    return stats
