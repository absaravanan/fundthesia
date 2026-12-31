"""``python -m data.sample``: fixture demo first if the database is empty, then every sample area."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def main() -> int:
    from data.sample import AREAS

    only = set(sys.argv[1:]) or set(AREAS)
    if only - set(AREAS):
        print(f"Unknown sample areas: {sorted(only - set(AREAS))}", file=sys.stderr)
        return 2

    from sqlalchemy import func, select

    from db.base import SessionLocal
    from db.insight_models import Insight
    from db.types import now
    from worker import migrate

    migrate()
    with SessionLocal() as db:
        empty = db.execute(select(func.count()).select_from(Insight)).scalar() == 0
    if empty:
        from data.hydrate import fixture_demo

        print("sample: empty database, running the fixture demo first")
        print(asyncio.run(fixture_demo()))

    t = now()
    for area in AREAS:
        if area not in only:
            continue
        mod = importlib.import_module(f"data.sample.{area}")
        with SessionLocal() as db:
            mod.clear(db)
            out = mod.seed(db, t)
            db.commit()
        print(f"sample {area}: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
