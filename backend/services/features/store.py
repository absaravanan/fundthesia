"""Point-in-time feature store: ``features(entity, name, value, as_of, available_at, source_ev)``.

Every number an agent may quote is computed here by code (ai-hedge-fund snapshot, FinRobot operators)
and gets an evidence row, so writers cite ``ev-`` IDs instead of typing numbers. Reads are as-of: a value
whose ``available_at`` is after the clock never comes back.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.data_models import Feature
from db.types import new_id, now
from services.evidence import store as evidence


def put(db: Session, *, entity: str, name: str, value: float | None, as_of: datetime, available_at: datetime,
        unit: str | None = None, value_json: Any = None, producer: str = "code", inputs: list[str] | None = None,
        run_id: str | None = None, with_evidence: bool = True) -> Feature:
    ev_id = None
    if with_evidence:
        ev = evidence.put(db, kind="feature", value={"entity": entity, "name": name, "value": value,
                                                     "as_of": as_of.isoformat(), "json": value_json},
                          unit=unit, producer=f"feature:{name}", available_at=available_at, inputs=inputs or [],
                          run_id=run_id)
        ev_id = ev.id
    stmt = insert(Feature).values(
        id=new_id("feat"), entity=entity, name=name, value=value, value_json=value_json, unit=unit, as_of=as_of,
        available_at=available_at, source_ev=ev_id, producer=producer, run_id=run_id, created_at=now(),
    ).on_conflict_do_update(constraint="uq_feature_point", set_={"value": value, "value_json": value_json,
                                                                  "available_at": available_at, "source_ev": ev_id})
    db.execute(stmt)
    db.flush()
    from db.measurements import write_key
    return db.execute(select(Feature).where(Feature.entity == entity, Feature.name == name, Feature.as_of == as_of,
                                            Feature.producer == producer, Feature.analysis_key == write_key())
                      .execution_options(populate_existing=True)).scalar_one()


def latest(db: Session, entity: str, name: str, as_of: datetime) -> Feature | None:
    from db.measurements import write_key
    return db.execute(
        select(Feature).where(Feature.entity == entity, Feature.name == name, Feature.available_at <= as_of)
        .order_by(Feature.as_of.desc(), (Feature.analysis_key == write_key()).desc()).limit(1)
    ).scalars().first()


def series(db: Session, entity: str, name: str, as_of: datetime, *, since: datetime | None = None
           ) -> list[tuple[datetime, float | None]]:
    q = select(Feature.as_of, Feature.value).where(Feature.entity == entity, Feature.name == name,
                                                   Feature.available_at <= as_of)
    if since:
        q = q.where(Feature.as_of >= since)
    return [(a, v) for a, v in db.execute(q.order_by(Feature.as_of))]
