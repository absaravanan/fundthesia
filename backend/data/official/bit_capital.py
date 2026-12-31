"""Import the pinned public BIT Capital catalogue and dated, partial factsheet holdings.

Run explicitly against the intended database: python -m data.official.bit_capital.
This import never runs as part of the fictional sample seeder.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from db.base import SessionLocal
from db.kg_models import Edge
from db.types import now
from services.kg import register
from services.kg.seed import ensure_instrument

CATALOGUE = Path(__file__).resolve().parents[3] / "data" / "bit-capital" / "catalogue.json"


def load(db, path: Path = CATALOGUE) -> dict:
    data = json.loads(path.read_text())
    at = now()
    total = 0
    for f in data["funds"]:
        attrs = {k: f[k] for k in ("isins", "source_url", "holdings_scope", "sample")}
        attrs.update(holdings_as_of=f.get("holdings_as_of"), retrieved_at=data["retrieved_at"],
                     factsheets=f["factsheets"], holdings_count=len(f["holdings"]))
        register.upsert_node(db, id=f["id"], kind="fund", name=f["name"], attrs=attrs,
                             pack="frontier", tier=1, status="core", actor="public:bitcap", recorded_at=at)
        # Close seed estimates when replacing a fund's book with a public disclosure.
        # This is a partial snapshot, so undisclosed residual positions are unknown.
        keys = {"instrument:" + h["security_key"].upper() for h in f["holdings"]}
        for e in db.execute(select(Edge).where(Edge.kind == "holds", Edge.src == f["id"],
                                               Edge.superseded_at.is_(None))).scalars():
            if e.dst not in keys:
                e.superseded_at = at
        for h in f["holdings"]:
            instrument = ensure_instrument(db, h["security_key"], actor="public:bitcap", at=at)
            register.add_edge(db, src=f["id"], dst=instrument, kind="holds", actor="public:bitcap",
                              recorded_at=at, valid_from=datetime.fromisoformat(f["holdings_as_of"]).replace(
                                  tzinfo=timezone.utc), attrs={
                                  **h, "estimate": False, "sample": False,
                                  "source": f["factsheets"][0]["url"], "scope": "top_10",
                                  "holdings_as_of": f["holdings_as_of"],
                                  "retrieved_at": data["retrieved_at"],
                              })
            total += 1
    db.flush()
    return {"funds": len(data["funds"]), "disclosed_holdings": total}


if __name__ == "__main__":
    with SessionLocal() as db:
        result = load(db)
        db.commit()
    print(result)
