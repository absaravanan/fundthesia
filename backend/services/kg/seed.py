"""Load the register and fund graph from a pack's config objects (entities, exposure, theses).

The frontier pack seed is plain files imported into ``config_objects`` at boot; this turns the active
rows into graph facts. It is idempotent: re-running only adds what changed (append-only history).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from services.config.store import ConfigView
from services.kg import register
from services.kg.queries import instrument_id
from services.workflow.clock import parse_dt

TYPE_TO_KIND = {"lab": "lab", "person": "person", "private_company": "private_company", "issuer": "issuer",
                "theme": "theme", "fund": "fund", "org": "org", "stealth": "stealth", "mandate": "mandate"}


def ensure_instrument(db: Session, ticker: str, *, actor: str = "seed", at: datetime | None = None) -> str:
    iid = instrument_id(ticker)
    if register.get_node(db, iid) is None:
        register.upsert_node(db, id=iid, kind="instrument", name=ticker.upper(), attrs={"ticker": ticker.upper()},
                             actor=actor, status="watch", recorded_at=at, valid_from=at)
    return iid


def load_entity(db: Session, body: dict[str, Any], *, pack: str, actor: str = "seed",
                at: datetime | None = None) -> str:
    view = ConfigView(db, pack)
    definition = view.body("entity_type", body["type"]) if view.has("entity_type", body["type"]) else {}
    kind = definition.get("kg_node") or TYPE_TO_KIND.get(body["type"], body["type"])
    attrs = {k: v for k, v in body.items() if k not in ("id", "type", "name", "tier", "identities", "channels",
                                                       "affiliations", "status", "holdings")}
    status = body.get("status") or ("core" if (body.get("tier") or 3) <= 1 else "watch")
    attrs["entity_type"] = body["type"]
    register.upsert_node(db, id=body["id"], kind=kind, name=body["name"], attrs=attrs, pack=pack,
                         tier=body.get("tier"), status=status, actor=actor, recorded_at=at, valid_from=at)
    for platform, handles in (body.get("identities") or {}).items():
        for h in handles if isinstance(handles, list) else [handles]:
            if h:
                try:
                    register.link_identity(db, node=body["id"], platform=platform, handle=str(h), anchor="declared",
                                           actor=actor, evidence=[{"source": "pack seed"}], recorded_at=at)
                except register.RegisterError:
                    pass
    for ch in body.get("channels") or []:
        register.add_channel(db, node=body["id"], type=ch["type"], connector_type=ch["connector_type"],
                             config=ch.get("config") or {}, cadence=ch.get("cadence"),
                             reliability=ch.get("reliability", "A"), actor=actor, pack_source=ch.get("source"))
    for t in body.get("tickers") or []:
        ensure_instrument(db, t, actor=actor, at=at)
    for a in body.get("affiliations") or []:
        org = a["org"]
        if register.get_node(db, org) is None:
            register.upsert_node(db, id=org, kind="org", name=a.get("org_name", org), pack=pack, actor=actor,
                                 status="watch", recorded_at=at, valid_from=at)
        register.record_affiliation(db, person=body["id"], org=org, role=a.get("role"),
                                    valid_from=parse_dt(a.get("from")) or at, valid_to=parse_dt(a.get("to")),
                                    source=a.get("source", "pack seed"), actor=actor, recorded_at=at)
    if kind == "fund":
        for h in body.get("holdings") or []:
            iid = ensure_instrument(db, h["ticker"], actor=actor, at=at)
            register.add_edge(db, src=body["id"], dst=iid, kind="holds",
                              attrs={"weight": h.get("weight"), "estimate": h.get("estimate", True),
                                     "source": h.get("source")},
                              valid_from=parse_dt(h.get("since")) or at, actor=actor, recorded_at=at)
    return body["id"]


def load_exposure(db: Session, body: dict[str, Any], *, actor: str = "seed", at: datetime | None = None) -> int:
    n = 0
    for e in body["edges"]:
        iid = ensure_instrument(db, e["ticker"], actor=actor, at=at)
        register.add_edge(db, src=body["entity"], dst=iid, kind="exposure", recorded_at=at, valid_from=at,
                          attrs={"direction": e["direction"], "weight": e.get("weight"),
                                 "disclosed": e.get("disclosed", False), "note": e.get("note"),
                                 "edge_type": e.get("edge_type", "economic"), "source": e.get("source")},
                          actor=actor)
        n += 1
    return n


def load_thesis(db: Session, body: dict[str, Any], *, pack: str, actor: str = "seed",
                at: datetime | None = None) -> str:
    tid = f"thesis:{body['id']}"
    register.upsert_node(db, id=tid, kind="thesis", name=body["title"], pack=pack, actor=actor, status="core",
                         recorded_at=at, valid_from=at, attrs={"stance": body.get("stance"), "falsifiers": body.get("falsifiers", []),
                                "signals": body.get("signals"), "code": body["id"]})
    for p in body.get("pillars") or []:
        pid = f"pillar:{body['id']}:{p['id']}"
        register.upsert_node(db, id=pid, kind="pillar", name=p["text"], pack=pack, actor=actor, status="core",
                             attrs={"falsifier": p.get("falsifier"), "thesis": tid}, recorded_at=at, valid_from=at)
        register.add_edge(db, src=pid, dst=tid, kind="pillar_of", actor=actor, recorded_at=at, valid_from=at)
    for t in body.get("about") or []:
        register.add_edge(db, src=tid, dst=ensure_instrument(db, t, actor=actor, at=at), kind="about", actor=actor,
                          recorded_at=at, valid_from=at)
    return tid


def load_register(db: Session, pack: str = "frontier", *, actor: str = "seed",
                  recorded_at: datetime | None = None) -> dict[str, int]:
    """``recorded_at`` = the seed date: the curated seed is treated as known from then (a stated look-ahead
    assumption for historical replays; agent and pipeline changes after it are bitemporal as usual)."""
    at = recorded_at
    view = ConfigView(db=db, pack=pack)
    stats = {"entities": 0, "exposure_edges": 0, "theses": 0}
    entities = view.list("entity")
    # orgs and labs before people (affiliations point at them)
    order = {"fund": 0, "lab": 1, "private_company": 1, "issuer": 1, "org": 1, "theme": 2, "person": 3}
    for row in sorted(entities, key=lambda r: order.get(r.body.get("type"), 2)):
        load_entity(db, row.body, pack=pack, actor=actor, at=at)
        stats["entities"] += 1
    for row in view.list("exposure"):
        stats["exposure_edges"] += load_exposure(db, row.body, actor=actor, at=at)
    for row in view.list("thesis"):
        load_thesis(db, row.body, pack=pack, actor=actor, at=at)
        stats["theses"] += 1
    db.flush()
    return stats
