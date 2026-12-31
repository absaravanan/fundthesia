"""Read queries over the knowledge graph used by steps, tools and the UI.

* ``exposure_paths(entity)``: lab → (parent | economic edge) → ticker, with direction, weight,
  disclosed/estimated, whether the fund holds it, and the theses that mention it.
* ``positions(fund, as_of)``: holdings at a date (bitemporal ``holds`` edges).
* ``thesis_state(thesis)``: pillars, falsifiers, linked issuers.
* ``exposure_tickers()``: the allow-list used by T2's ticker check.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Edge, Node
from services.kg.register import _bitemporal, edges_as_of, get_node, resolve_id

FUND_ID = "fund:bit_global_technology_leaders"


def instrument_id(ticker: str) -> str:
    return ticker if ticker.startswith("instrument:") else f"instrument:{ticker.upper()}"


def default_fund(db):
    from services.workspaces.runtime import resolve
    return resolve(db, allow_archived=True).portfolio_fund


def held_tickers(db: Session, as_of: datetime | None = None, fund: str | None = None) -> dict[str, dict]:
    out = {}
    fund = fund or default_fund(db)
    if fund is None:
        return out
    from services.portfolio.imports import latest_snapshot, snapshot_positions
    snapshot = latest_snapshot(db, fund, effective_at=as_of, knowledge_cutoff=as_of)
    if snapshot is not None:
        from collections import Counter
        rows = snapshot_positions(db, snapshot)
        symbols = Counter((row.ticker or row.instrument_id).upper() for row in rows)
        return {(p.instrument_id if symbols[(p.ticker or p.instrument_id).upper()] > 1 else p.ticker or p.instrument_id):
                {"weight": float(p.weight), "since": snapshot.effective_at,
                "instrument_id": p.instrument_id, "name": p.name, "asset_class": p.asset_class,
                "display_ticker": p.ticker, "ticker_ambiguous": symbols[(p.ticker or p.instrument_id).upper()] > 1,
                "snapshot_id": snapshot.id, "source": snapshot.source_name,
                "holdings_as_of": snapshot.effective_at.date().isoformat(), "sample": snapshot.sample}
                for p in rows}
    for e in edges_as_of(db, kind="holds", src=fund, as_of=as_of):
        n = db.get(Node, e.dst)
        if n is not None:
            out[n.attrs.get("ticker", n.name)] = {"weight": e.attrs.get("weight"), "since": e.valid_from}
    return out


def exposure_paths(db: Session, entity: str, as_of: datetime | None = None) -> list[dict[str, Any]]:
    entity = resolve_id(db, entity)
    held = held_tickers(db, as_of)
    held_by_id = {row['instrument_id']: row for row in held.values() if row.get('instrument_id')}
    paths = []
    for e in edges_as_of(db, kind="exposure", src=entity, as_of=as_of):
        inst = db.get(Node, e.dst)
        ticker = inst.attrs.get("ticker", inst.name) if inst else e.dst
        holding = held_by_id.get(e.dst) or held.get(ticker)
        theses = [db.get(Node, t.src).id for t in edges_as_of(db, kind="about", dst=e.dst, as_of=as_of)]
        paths.append({
            "entity": entity, "ticker": ticker, "instrument_id": e.dst, "direction": e.attrs.get("direction"),
            "edge_type": e.attrs.get("edge_type", "economic"), "weight": e.attrs.get("weight"),
            "disclosed": e.attrs.get("disclosed", False), "note": e.attrs.get("note"),
            "held": holding is not None, "fund_weight": (holding or {}).get("weight"), "theses": theses,
            "path": f"{entity} -[{e.attrs.get('direction')}]-> {ticker}",
        })
    return sorted(paths, key=lambda p: (not p["held"], -(p["weight"] or 0)))


def exposure_tickers(db: Session, as_of: datetime | None = None) -> set[str]:
    tick = set()
    for e in edges_as_of(db, kind="exposure", as_of=as_of):
        n = db.get(Node, e.dst)
        if n is not None:
            tick.add(n.attrs.get("ticker", n.name).upper())
    tick |= {t.upper() for t in held_tickers(db, as_of)}
    return tick


def positions(db: Session, fund: str | None = None, as_of: datetime | None = None) -> list[dict[str, Any]]:
    held = held_tickers(db, as_of, fund)
    return [{"ticker": t, **v} for t, v in sorted(held.items(), key=lambda kv: -(kv[1].get("weight") or 0))]


def thesis_state(db: Session, thesis: str, as_of: datetime | None = None) -> dict[str, Any]:
    n = get_node(db, thesis)
    if n is None:
        raise KeyError(thesis)
    pillars = []
    for e in edges_as_of(db, kind="pillar_of", dst=n.id, as_of=as_of):
        p = db.get(Node, e.src)
        pillars.append({"id": p.id, "text": p.name, "falsifier": p.attrs.get("falsifier")})
    about = [db.get(Node, e.dst).attrs.get("ticker", e.dst) for e in edges_as_of(db, kind="about", src=n.id,
                                                                                 as_of=as_of)]
    return {"id": n.id, "title": n.name, "stance": n.attrs.get("stance"), "pillars": pillars, "about": about,
            "falsifiers": n.attrs.get("falsifiers", []), "signals": n.attrs.get("signals")}


def theses_for_ticker(db: Session, ticker: str, as_of: datetime | None = None) -> list[str]:
    return [e.src for e in edges_as_of(db, kind="about", dst=instrument_id(ticker), as_of=as_of)]


def entities_of_kind(db: Session, kind: str) -> list[Node]:
    return list(db.execute(select(Node).where(Node.kind == kind, Node.redirect_to.is_(None))).scalars())


def neighbours(db: Session, node: str, as_of: datetime | None = None) -> list[dict[str, Any]]:
    node = resolve_id(db, node)
    q = _bitemporal(select(Edge).where((Edge.src == node) | (Edge.dst == node)), Edge, as_of)
    return [{"kind": e.kind, "src": e.src, "dst": e.dst, "attrs": e.attrs} for e in db.execute(q).scalars()]
