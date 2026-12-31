"""As-filed fundamentals from the SEC companyfacts API: a fact counts only from its filing date.

A restatement is a new row with a later ``filed_at`` (and ``restated`` pointing at the accession it
supersedes); ``as_filed(concept, period_end, as_of)`` returns the value an investor could have known then.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.data_models import Fundamental
from db.types import new_id
from services.workflow.clock import parse_dt

CONCEPTS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "NetIncomeLoss",
            "OperatingIncomeLoss", "CashAndCashEquivalentsAtCarryingValue", "PaymentsToAcquirePropertyPlantAndEquipment",
            "RevenueRemainingPerformanceObligation", "LongTermDebt", "GrossProfit")


def load_facts(db: Session, *, cik: str, ticker: str | None, facts: Iterable[dict[str, Any]]) -> int:
    """facts: {concept, end, start?, val, unit, form, accn, filed} (the SEC companyfacts shape)."""
    rows = sorted(facts, key=lambda f: str(f.get("filed")))
    seen: dict[tuple[str, str], str] = {}
    n = 0
    for f in rows:
        concept, end = f["concept"], str(f["end"])
        prev = seen.get((concept, end))
        res = db.execute(insert(Fundamental).values(
            id=new_id("fund"), cik=str(cik), ticker=ticker, concept=concept, period_end=parse_dt(end).date(),
            period_start=parse_dt(f["start"]).date() if f.get("start") else None, value=float(f["val"]),
            unit=f.get("unit"), form=f.get("form"), accession=f["accn"], filed_at=parse_dt(f["filed"]),
            restated=prev if prev and prev != f["accn"] else None,
        ).on_conflict_do_nothing(constraint="uq_fundamental_fact").returning(Fundamental.id))
        n += 1 if res.scalar() is not None else 0
        seen[(concept, end)] = f["accn"]
    db.flush()
    return n


def fetch_company_facts(cik: str, concepts: Iterable[str] = CONCEPTS) -> list[dict[str, Any]]:
    """Read the SEC's public companyfacts JSON with a declared contact identity."""
    import os

    import httpx

    identity = os.getenv('EDGAR_IDENTITY', '').strip()
    if '@' not in identity:
        raise ValueError('EDGAR_IDENTITY must declare a research/company name and contact email')
    response = httpx.get(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json',
        headers={'User-Agent': identity, 'Accept': 'application/json'}, timeout=30)
    response.raise_for_status()
    data = response.json()
    out = []
    for concept in concepts:
        node = (data.get("facts", {}).get("us-gaap", {}) or {}).get(concept)
        if not node:
            continue
        for unit, points in node.get("units", {}).items():
            for p in points:
                out.append({"concept": concept, "unit": unit, **{k: p.get(k) for k in ("end", "start", "val", "form",
                                                                                          "accn", "filed")}})
    return out


def as_filed(db: Session, *, cik: str, concept: str, period_end: str, as_of: datetime) -> Fundamental | None:
    return db.execute(select(Fundamental).where(
        Fundamental.cik == str(cik), Fundamental.concept == concept,
        Fundamental.period_end == parse_dt(period_end).date(), Fundamental.filed_at <= as_of,
    ).order_by(Fundamental.filed_at.desc()).limit(1)).scalars().first()
