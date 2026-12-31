"""Talent-flow matrix (REVIEW_V4 I14): lab → lab moves from bitemporal affiliations (as known at ``as_of``), per
quarter, net flow per org, and co-author groups that leave the same org together (co-authorship from paper items'
resolved person entities and shared model-card cohorts)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from itertools import combinations
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from db.kg_models import Affiliation, Node
from db.platform_models import SourceItem
from services.features import operators as op


def _known(q, as_of: datetime):
    return q.where(Affiliation.recorded_at <= as_of,
                   or_(Affiliation.superseded_at.is_(None), Affiliation.superseded_at > as_of))


def moves(db: Session, since: datetime, as_of: datetime) -> list[dict[str, Any]]:
    ends = db.execute(_known(select(Affiliation).where(Affiliation.valid_to.is_not(None), Affiliation.valid_to > since,
                                                       Affiliation.valid_to <= as_of), as_of)).scalars().all()
    out = []
    for e in ends:
        nxt = db.execute(_known(select(Affiliation).where(
            Affiliation.person_id == e.person_id, Affiliation.org_id != e.org_id,
            Affiliation.valid_from >= e.valid_to - timedelta(days=90), Affiliation.valid_from <= as_of), as_of)
            .order_by(Affiliation.valid_from)).scalars().first()
        out.append({"person": e.person_id, "from": e.org_id, "to": nxt.org_id if nxt else "stealth/unknown",
                    "at": e.valid_to})
    return out


def coauthors(db: Session, people: set[str], as_of: datetime) -> dict[str, set[str]]:
    g: dict[str, set[str]] = defaultdict(set)
    if not people:
        return g
    for (ents,) in db.execute(select(SourceItem.entities).where(SourceItem.kind == "paper",
                                                                SourceItem.available_at <= as_of)):
        ps = [e for e in ents or [] if e in people]
        for a, b in combinations(ps, 2):
            g[a].add(b)
            g[b].add(a)
    cards: dict[str, list[str]] = defaultdict(list)
    for n in db.execute(select(Node).where(Node.id.in_(people))).scalars():
        for c in (n.attrs or {}).get("card_contributor_of") or []:
            cards[c].append(n.id)
    for ps in cards.values():
        for a, b in combinations(ps, 2):
            g[a].add(b)
            g[b].add(a)
    return g


def talent_matrix(db: Session, since: datetime, as_of: datetime) -> dict[str, dict[str, int]]:
    return op.talent_flow((m["from"], m["to"]) for m in moves(db, since, as_of))


def talent_flow(db: Session, since: datetime, as_of: datetime, *, window_days: int = 60) -> dict[str, Any]:
    ms = moves(db, since, as_of)
    net: dict[str, int] = defaultdict(int)
    for m in ms:
        net[m["from"]] -= 1
        net[m["to"]] += 1
    groups = op.group_departures(ms, coauthors(db, {m["person"] for m in ms}, as_of), window_days=window_days)
    return {"since": since.isoformat(), "as_of": as_of.isoformat(),
            "matrix": op.talent_flow((m["from"], m["to"]) for m in ms),
            "quarters": op.talent_flow_quarterly((m["from"], m["to"], m["at"]) for m in ms),
            "net": dict(sorted(net.items(), key=lambda kv: kv[1])), "groups": groups, "moves": len(ms)}
