"""SEC Form D normaliser (ARCHITECTURE §4.2: private labs appear on EDGAR only as Form D raises).

``edgar`` filing items with form ``D`` / ``D/A`` → the Form D XML (``primary_doc.xml``) → a normalised
offering ``{issuer, cik, accession, filed_at, industry, total_offering, amount_sold, related_persons}`` →

* ``features``: ``form_d.amount_sold`` / ``form_d.total_offering`` per issuer (as-of the filing date);
* ``discovery.from_form_d``: a new issuer whose related persons include alumni of tracked labs becomes a
  stealth / spinout candidate.

Network: one GET per new filing at SEC's archive (declared User-Agent); tests pass an httpx transport.
"""

from __future__ import annotations

import logging
import os
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.data_models import Feature
from db.kg_models import Affiliation, Node
from db.platform_models import SourceItem
from services.workflow.clock import parse_dt

logger = logging.getLogger(__name__)

FORMS = ("D", "D/A")
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/primary_doc.xml"


def _strip_ns(root: ET.Element) -> ET.Element:
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def _text(el: ET.Element | None, path: str) -> str | None:
    if el is None:
        return None
    node = el.find(path)
    return node.text.strip() if node is not None and node.text else None


def _num(v: str | None) -> float | None:
    if v in (None, "", "Indefinite"):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def parse_form_d_xml(xml: str | bytes) -> dict[str, Any]:
    """Parse SEC Form D XML (``edgarSubmission``) into the fields discovery and features need."""
    root = _strip_ns(ET.fromstring(xml))
    issuer = root.find("primaryIssuer")
    offering = root.find("offeringData")
    persons = []
    for p in root.iter("relatedPersonInfo"):
        first = _text(p, "relatedPersonName/firstName") or ""
        middle = _text(p, "relatedPersonName/middleName") or ""
        last = _text(p, "relatedPersonName/lastName") or ""
        name = " ".join(x for x in (first, middle, last) if x).strip()
        rels = [r.text.strip() for r in p.iter("relationship") if r.text]
        if name:
            persons.append({"name": name, "relationships": rels})
    sales = offering.find("offeringSalesAmounts") if offering is not None else None
    return {
        "issuer": _text(issuer, "entityName"),
        "cik": (_text(issuer, "cik") or "").lstrip("0") or None,
        "jurisdiction": _text(issuer, "jurisdictionOfInc"),
        "year_of_inc": _text(issuer, "yearOfInc/value"),
        "industry": _text(offering, "industryGroup/industryGroupType"),
        "total_offering": _num(_text(sales, "totalOfferingAmount")),
        "amount_sold": _num(_text(sales, "totalAmountSold")),
        "amount_remaining": _num(_text(sales, "totalRemaining")),
        "date_of_first_sale": _text(offering, "typeOfFiling/dateOfFirstSale/value"),
        "is_amendment": (_text(offering, "typeOfFiling/newOrAmendment/isAmendment") or "").lower() == "true",
        "investors": _num(_text(offering, "investors/totalNumberAlreadyInvested")),
        "related_persons": persons,
    }


def form_d_items(db: Session, *, since: datetime | None = None, limit: int = 200) -> list[SourceItem]:
    q = select(SourceItem).where(SourceItem.kind == "filing", SourceItem.meta["form"].astext.in_(FORMS))
    if since is not None:
        q = q.where(SourceItem.first_seen_at >= since)
    return list(db.execute(q.order_by(SourceItem.first_seen_at).limit(limit)).scalars())


def _processed(db: Session, accession: str) -> bool:
    return db.execute(select(Feature.id).where(Feature.producer == "form_d",
                                               Feature.value_json["accession"].astext == accession).limit(1)
                      ).first() is not None


def alumni_names(db: Session) -> set[str]:
    """People with any affiliation (current or ended) to a tracked lab."""
    labs = select(Node.id).where(Node.kind == "lab")
    q = select(Node.name).join(Affiliation, Affiliation.person_id == Node.id).where(Affiliation.org_id.in_(labs))
    return set(db.execute(q).scalars())


def normalise(item_meta: dict[str, Any], parsed: dict[str, Any]) -> dict[str, Any]:
    """Merge filing metadata with the parsed XML into the shape ``discovery.from_form_d`` takes."""
    return {
        "issuer": parsed.get("issuer") or item_meta.get("company"),
        "cik": parsed.get("cik") or str(item_meta.get("cik") or ""),
        "accession": item_meta.get("accession"),
        "filed_at": item_meta.get("filing_date"),
        "form": item_meta.get("form"),
        "industry": parsed.get("industry"),
        "total_offering": parsed.get("total_offering"),
        "amount_sold": parsed.get("amount_sold"),
        "investors": parsed.get("investors"),
        "related_persons": [p["name"] for p in parsed.get("related_persons") or []],
        "related_roles": parsed.get("related_persons") or [],
    }


async def fetch_xml(cik: str, accession: str, *, transport: Any = None) -> str:
    url = ARCHIVE.format(cik=int(cik), acc=accession.replace("-", ""))
    ua = os.getenv("EDGAR_IDENTITY", "fundthesia/0.2 research crawler")
    async with httpx.AsyncClient(timeout=30, transport=transport, headers={"User-Agent": ua}) as c:
        r = await c.get(url)
        r.raise_for_status()
        return r.text


async def ingest_form_d(*, since: datetime | None = None, transport: Any = None, limit: int = 200,
                        db_factory: Any = None) -> dict[str, int]:
    """Job: normalise new Form D filings → features + stealth/spinout candidates."""
    from db.base import SessionLocal
    from services.features.store import put as put_feature
    from services.kg.discovery import from_form_d

    db_factory = db_factory or SessionLocal
    stats = {"filings": 0, "parsed": 0, "candidates": 0, "errors": 0, "skipped": 0}
    with db_factory() as db:
        todo = [(i.item_id, dict(i.meta or {})) for i in form_d_items(db, since=since, limit=limit)]
        alumni = alumni_names(db)
    for item_id, meta in todo:
        stats["filings"] += 1
        acc = meta.get("accession")
        with db_factory() as db:
            if not acc or _processed(db, acc):
                stats["skipped"] += 1
                continue
        try:
            parsed = parse_form_d_xml(await fetch_xml(str(meta.get("cik")), acc, transport=transport))
        except Exception as exc:  # noqa: BLE001 - one bad filing must not stop the job
            logger.warning("form D %s: %s", acc, exc)
            stats["errors"] += 1
            continue
        rec = normalise(meta, parsed)
        filed = parse_dt(rec["filed_at"]) if rec.get("filed_at") else None
        with db_factory() as db:
            entity = f"cik:{rec['cik']}"
            if filed is not None:  # marker: this accession is processed, even without amounts
                put_feature(db, entity=entity, name="form_d.filing", value=1.0, as_of=filed, available_at=filed,
                            producer="form_d", with_evidence=False,
                            value_json={"accession": acc, "issuer": rec["issuer"], "item_id": item_id})
            for name in ("amount_sold", "total_offering"):
                if filed is not None and rec.get(name) is not None:
                    put_feature(db, entity=entity, name=f"form_d.{name}", value=rec[name], as_of=filed,
                                available_at=filed, unit="USD", producer="form_d",
                                value_json={"accession": acc, "issuer": rec["issuer"], "item_id": item_id,
                                            "related_persons": rec["related_persons"]})
            stats["parsed"] += 1
            stats["candidates"] += from_form_d(db, [rec], alumni)
            db.commit()
    return stats
