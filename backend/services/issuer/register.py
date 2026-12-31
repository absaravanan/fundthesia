"""Issuer register: ticker → SEC identity (CIK, legal and former names, fiscal year end, SIC) → register entity,
identity link and EDGAR channel → a one-off (unscheduled) EDGAR connection for the deep dive.

Deterministic by design: identity comes from SEC's own ticker map and submissions API, so there is nothing for a
model to guess. Collision names (other SEC registrants whose names share the ticker's word, e.g. an unrelated
company called "Iren …") are recorded so downstream filters can exclude them.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"


@dataclass
class IssuerIdentity:
    ticker: str
    cik: int
    legal_name: str
    former_names: list[str] = field(default_factory=list)
    fiscal_year_end: str | None = None  # MMDD
    sic: str | None = None
    sic_description: str | None = None
    exchanges: list[str] = field(default_factory=list)
    collision_names: list[str] = field(default_factory=list)
    filer_category: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def identity_from_sec(ticker: str, tickers_json: dict[str, Any], submissions: dict[str, Any]) -> IssuerIdentity:
    """Pure: build the identity from SEC payloads (unit-tested without network)."""
    t = ticker.upper()
    rows = list(tickers_json.values()) if isinstance(tickers_json, dict) else tickers_json
    row = next((r for r in rows if str(r.get("ticker", "")).upper() == t), None)
    if row is None:
        raise LookupError(f"ticker {t} is not in SEC's ticker map")
    cik = int(row["cik_str"])
    word = re.sub(r"[^a-z]", "", t.lower())
    collisions = sorted({r["title"] for r in rows if int(r["cik_str"]) != cik and word and len(word) >= 3
                         and re.search(rf"\b{re.escape(word)}\b", str(r.get("title", "")).lower())})[:20]
    return IssuerIdentity(ticker=t, cik=cik, legal_name=submissions.get("name") or row.get("title"),
                          former_names=[f.get("name") for f in submissions.get("formerNames") or [] if f.get("name")],
                          fiscal_year_end=submissions.get("fiscalYearEnd"), sic=submissions.get("sic"),
                          sic_description=submissions.get("sicDescription"),
                          exchanges=[e for e in submissions.get("exchanges") or [] if e],
                          collision_names=collisions, filer_category=submissions.get("category"))


async def resolve(ticker: str, *, user_agent: str) -> IssuerIdentity:
    headers = {"User-Agent": user_agent, "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=30, headers=headers) as client:
        tickers = (await client.get(TICKERS_URL)).raise_for_status().json()
        t = ticker.upper()
        row = next((r for r in tickers.values() if str(r.get("ticker", "")).upper() == t), None)
        if row is None:
            raise LookupError(f"ticker {t} is not in SEC's ticker map")
        subs = (await client.get(SUBMISSIONS_URL.format(cik=int(row["cik_str"])))).raise_for_status().json()
    return identity_from_sec(ticker, tickers, subs)


DEEP_DIVE_FORMS = ["10-K", "10-Q", "20-F", "40-F", "8-K", "6-K", "424B2", "424B3", "424B4", "424B5", "424B7",
                   "S-3", "S-3ASR", "F-3", "S-1"]


def edgar_config(identity: IssuerIdentity, *, user_agent: str, lookback_days: int = 365,
                 max_documents: int = 60) -> dict[str, Any]:
    return {"user_agent": user_agent, "ciks": [f"{identity.ticker}:{identity.cik}"], "form_types": DEEP_DIVE_FORMS,
            "lookback_days": lookback_days, "fetch_documents": True, "fetch_exhibits": True,
            "exhibit_types": ["EX-99", "EX-10", "EX-4", "EX-1"], "max_exhibits_per_filing": 3,
            "max_documents_per_run": max_documents}


def ensure_registered(db, identity: IssuerIdentity, *, user_agent: str, lookback_days: int = 365,
                      max_documents: int = 60, actor: str = "issuer_deep_dive") -> dict[str, Any]:
    """Upsert the instrument entity, its SEC identity and EDGAR channel, and a disabled one-off connection.

    Never enables a schedule: recurring collection stays a separate, deliberate action."""
    from sqlalchemy import select

    from db.kg_models import Node
    from db.platform_models import Connection
    from db.types import new_id
    from services.kg import register as reg

    node_id = f"instrument:{identity.ticker}"
    existing = db.get(Node, node_id)
    pack = existing.pack if existing is not None else "research"
    attrs = {"ticker": identity.ticker, "sec_cik": identity.cik, "legal_name": identity.legal_name,
             "former_names": identity.former_names, "fiscal_year_end": identity.fiscal_year_end,
             "sic": identity.sic, "sic_description": identity.sic_description, "exchanges": identity.exchanges,
             "collision_names": identity.collision_names}
    reg.upsert_node(db, id=node_id, kind="instrument", name=existing.name if existing else identity.ticker,
                    attrs=attrs, pack=pack, actor=actor, rationale="SEC identity for issuer deep dive",
                    snapshot_metadata=False)
    try:
        reg.link_identity(db, node=node_id, platform="sec_cik", handle=str(identity.cik), numeric_id=str(identity.cik),
                          anchor="declared", confidence=100, actor=actor)
    except reg.RegisterError:
        pass  # already linked to this node under a different handle form; identity stays as recorded
    cfg = edgar_config(identity, user_agent=user_agent, lookback_days=lookback_days, max_documents=max_documents)
    public_cfg = {k: v for k, v in cfg.items() if k != "user_agent"}
    reg.add_channel(db, node=node_id, type="edgar", connector_type="edgar", config=public_cfg, actor=actor,
                    rationale="primary filings, exhibits and prospectus supplements")
    slug = f"issuer-edgar-{identity.cik}"
    conn = db.execute(select(Connection).where(Connection.slug == slug)).scalar_one_or_none()
    if conn is None:
        conn = Connection(connection_id=new_id("conn"), connector_type="edgar", category="source",
                          name=f"{identity.ticker} SEC filings and exhibits (deep dive)", slug=slug, config=cfg,
                          secrets={}, is_enabled=False, tags=["issuer-deep-dive", identity.ticker],
                          meta={"entity": node_id, "managed_by": actor})
        db.add(conn)
    else:
        conn.config = cfg
    db.flush()
    return {"node_id": node_id, "connection_id": conn.connection_id, "config": public_cfg}
