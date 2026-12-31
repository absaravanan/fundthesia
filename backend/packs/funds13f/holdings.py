"""13F holdings: parse the information table, store by FILING date, read as of a date, and the pack's operators
(quarter deltas, overlap with our book, crowding). Pure functions take rows; I/O stays in the loaders."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from lxml import etree
from sqlalchemy import select

from db.types import new_id
from packs.funds13f.models import Holding13F

CUSIP_TICKERS = {"67066G104": "NVDA", "594918104": "MSFT", "023135106": "AMZN", "595112103": "MU",
                 "46271Q104": "IREN", "02079K305": "GOOGL", "30303M102": "META", "550021109": "LITE"}


def parse_infotable(xml: bytes) -> list[dict[str, Any]]:
    root = etree.fromstring(xml)
    out = []
    for it in root.iter():
        if not (isinstance(it.tag, str) and it.tag.endswith("infoTable")):
            continue
        def get(name: str, node=it) -> str | None:
            return next((c.text for c in node.iter() if isinstance(c.tag, str) and c.tag.endswith(name)), None)
        out.append({"issuer": get("nameOfIssuer"), "cusip": get("cusip"), "value_usd": float(get("value") or 0) * 1.0,
                    "shares": float(get("sshPrnamt") or 0), "put_call": get("putCall")})
    return out


def store(db, *, filer_cik: str, accession: str, filed_at: datetime, period: str, rows: list[dict[str, Any]]) -> int:
    if db.execute(select(Holding13F).where(Holding13F.accession == accession)).first():
        return 0
    for r in rows:
        db.add(Holding13F(id=new_id("h13f"), filer_cik=filer_cik, accession=accession, filed_at=filed_at, period=period,
                          cusip=r["cusip"], issuer=r["issuer"], ticker=CUSIP_TICKERS.get(r["cusip"]),
                          value_usd=r["value_usd"], shares=r["shares"], put_call=r.get("put_call")))
    db.flush()
    return len(rows)


def holdings_as_of(db, filer_cik: str, as_of: datetime, period: str | None = None) -> list[dict[str, Any]]:
    """Latest 13F *filed* on or before as_of (late filings are invisible until their filing date)."""
    q = select(Holding13F).where(Holding13F.filer_cik == filer_cik, Holding13F.filed_at <= as_of)
    if period:
        q = q.where(Holding13F.period == period)
    rows = db.execute(q).scalars().all()
    if not rows:
        return []
    latest = max(r.period for r in rows)
    rows = [r for r in rows if r.period == latest]
    acc = max(rows, key=lambda r: r.filed_at).accession  # amendments: the latest filing for that period
    return [{"ticker": r.ticker, "cusip": r.cusip, "issuer": r.issuer, "value_usd": r.value_usd, "shares": r.shares,
             "period": r.period, "filed_at": r.filed_at.isoformat()} for r in rows if r.accession == acc]


# ---- operators (pure) ---------------------------------------------------------------------------


def deltas(prev: list[dict[str, Any]], cur: list[dict[str, Any]]) -> list[dict[str, Any]]:
    p = {r["cusip"]: r for r in prev}
    c = {r["cusip"]: r for r in cur}
    out = []
    for cusip in set(p) | set(c):
        a, b = p.get(cusip, {}).get("shares", 0.0), c.get(cusip, {}).get("shares", 0.0)
        if a == b:
            continue
        kind = "new" if a == 0 else "exit" if b == 0 else "add" if b > a else "trim"
        row = c.get(cusip) or p.get(cusip)
        out.append({"cusip": cusip, "ticker": row.get("ticker"), "issuer": row["issuer"], "kind": kind,
                    "shares_before": a, "shares_after": b, "change_pct": round(100 * (b / a - 1), 1) if a else None})
    return sorted(out, key=lambda r: (r["kind"] not in ("new", "exit"), r["issuer"]))


def overlap(peer: list[dict[str, Any]], ours: set[str]) -> dict[str, Any]:
    tickers = {r["ticker"] for r in peer if r.get("ticker")}
    shared = sorted(tickers & ours)
    total = sum(r["value_usd"] for r in peer) or 1.0
    return {"shared": shared, "share_of_peer_value": round(sum(r["value_usd"] for r in peer if r.get("ticker") in ours)
                                                           / total, 4), "n_peer": len(peer)}


def crowding(books: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    holders: dict[str, set[str]] = defaultdict(set)
    weight: dict[str, list[float]] = defaultdict(list)
    for fund, rows in books.items():
        total = sum(r["value_usd"] for r in rows) or 1.0
        for r in rows:
            t = r.get("ticker") or r["cusip"]
            holders[t].add(fund)
            weight[t].append(r["value_usd"] / total)
    return sorted(({"ticker": t, "holders": len(h), "mean_weight": round(sum(weight[t]) / len(weight[t]), 4)}
                   for t, h in holders.items()), key=lambda r: (-r["holders"], -r["mean_weight"]))


def position_change_proxy(own_13f_deltas: list[dict[str, Any]], flagged_tickers: set[str]) -> dict[str, Any]:
    """BIT position-change proxy: did our alerts flag the drivers of BIT's own next-quarter re-positioning?"""
    moved = {d["ticker"] for d in own_13f_deltas if d.get("ticker") and d["kind"] in ("new", "exit", "add")}
    hit = moved & flagged_tickers
    return {"moved": sorted(moved), "flagged_before": sorted(hit),
            "recall": round(len(hit) / len(moved), 3) if moved else None}
