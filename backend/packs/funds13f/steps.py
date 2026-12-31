"""funds13f pack steps: built from the generic step API and the pack's operators — no harness change."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select

from packs.funds13f import holdings as h
from packs.funds13f.models import Holding13F
from services.workflow.step import StepContext, step

OWN_CIK_DEFAULT = "2053305"  # BIT Capital GmbH


def ingest_items(db, as_of: datetime) -> dict[str, int]:
    """Store the holdings rows of every 13F information-table item (edgar stream ``thirteenf``) visible as of the
    clock, by FILING date. Idempotent per accession (``holdings.store``)."""
    from db.platform_models import SourceItem
    from services.workflow.clock import parse_dt

    rows = db.execute(select(SourceItem).where(SourceItem.kind == "holding_13f", SourceItem.available_at <= as_of)
                      ).scalars().all()
    filings = stored = 0
    for it in rows:
        m = it.meta or {}
        recs = [r for r in m.get("holdings") or [] if r.get("cusip") and r.get("issuer")]
        n = h.store(db, filer_cik=str(m.get("filer_cik") or m.get("cik")), accession=m.get("accession") or it.external_id,
                    filed_at=parse_dt(m.get("filed_at") or m.get("filing_date")) or it.available_at,
                    period=str(m.get("period") or m.get("report_date")), rows=recs)
        filings += bool(n)
        stored += n
    return {"items": len(rows), "new_filings": filings, "rows": stored}


@step("funds13f.ingest", input="None", output="dict")
def ingest(ctx: StepContext, _: Any) -> dict:
    with ctx.session() as db:
        out = ingest_items(db, ctx.clock.as_of)
        db.commit()
    return out


def flagged_tickers(db, start: datetime | None, end: datetime) -> set[str]:
    """Tickers our critical/high insights pointed at (exposure paths or forecast) in ``(start, end]``."""
    from db.insight_models import Insight

    q = select(Insight).where(Insight.tier.in_(("critical", "high")), Insight.available_at <= end)
    if start is not None:
        q = q.where(Insight.available_at > start)
    out: set[str] = set()
    for i in db.execute(q).scalars():
        out |= {p["ticker"] for p in (i.exposure_paths or []) if p.get("ticker")}
        if (i.forecast or {}).get("ticker"):
            out.add(i.forecast["ticker"])
    return out


def _periods(db, cik: str, as_of: datetime) -> list[str]:
    return sorted({r.period for r in db.execute(select(Holding13F).where(
        Holding13F.filer_cik == cik, Holding13F.filed_at <= as_of)).scalars()})


@step("funds13f.review", input="None", output="dict")
def quarterly_review(ctx: StepContext, _: Any) -> dict:
    """Quarterly peer review: deltas per filer, overlap with our book, crowding; BIT position-change proxy."""
    from services.insights.products.signals import store_product
    from services.kg.queries import held_tickers
    from services.workflow.clock import parse_dt

    funds = [r.body for r in ctx.view.list("entity") if r.body.get("type") == "fund" and r.body.get("cik")]
    filers = [f["cik"] for f in funds]
    own = next((f["cik"] for f in funds if f.get("own")), OWN_CIK_DEFAULT if OWN_CIK_DEFAULT in filers else None)
    out, books = {}, {}
    proxy: dict[str, Any] = {"own_cik": own, "recall": None}
    with ctx.session() as db:
        ours = set(held_tickers(db, ctx.clock.as_of))
        for cik in filers:
            cur = h.holdings_as_of(db, cik, ctx.clock.as_of)
            if not cur:
                out[cik] = {"coverage_gap": "no 13F visible as of the clock"}
                continue
            periods = _periods(db, cik, ctx.clock.as_of)
            prev = h.holdings_as_of(db, cik, ctx.clock.as_of, period=periods[-2]) if len(periods) > 1 else []
            books[cik] = cur
            out[cik] = {"period": cur[0]["period"], "deltas": h.deltas(prev, cur), "overlap": h.overlap(cur, ours)}
            if cik == own:
                # Our signals in the quarter ending at the new snapshot's period vs BIT's re-positioning in it.
                lo = parse_dt(periods[-2]) if len(periods) > 1 else None
                hi = parse_dt(cur[0]["period"])
                flagged = flagged_tickers(db, lo, hi) if hi else set()
                proxy = {"own_cik": own, "window": [periods[-2] if len(periods) > 1 else None, cur[0]["period"]],
                         **h.position_change_proxy(out[cik]["deltas"], flagged)}
    result = {"filers": out, "crowding": h.crowding(books)[:25], "position_change_proxy": proxy}
    body = "\n".join(f"- {cik}: {len(v.get('deltas', []))} changes, overlap {v.get('overlap', {}).get('shared')}"
                     for cik, v in out.items())
    if proxy.get("recall") is not None:
        body += (f"\n\nBIT position-change proxy: {len(proxy['flagged_before'])}/{len(proxy['moved'])} re-positioned "
                 f"names were flagged by our alerts beforehand (recall {proxy['recall']}). A relevance sanity check, "
                 "not alpha.")
    result["product_id"] = store_product("peer_review", "13f", f"Peer-fund 13F review {ctx.clock.as_of.date()}", body,
                                         result, audience="investment", period=ctx.clock.as_of.date().isoformat())
    return result
