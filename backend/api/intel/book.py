"""Book (Investment): positions with lab-signal counts, contested flags, follow-ups; position detail; exposure."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select

from api.common import VISIBLE, cards, parse_as_of, sort_key
from db.base import SessionLocal
from db.insight_models import DecisionLog, Insight, Product
from db.kg_models import Node
from db.types import now
from services.auth import Principal, current_principal
from services.features.prices import closes
from services.investments.relevance import finding_direction
from services.kg.queries import default_fund, exposure_paths, instrument_id, positions
from services.kg.register import edges_as_of

router = APIRouter(prefix="/intel", tags=["intel"])


def _touching(db, ticker: str, since, at, *, instrument=None, ticker_allowed=True) -> list[Insight]:
    rows = db.execute(select(Insight).where(Insight.available_at > since, Insight.available_at <= at,
                                            Insight.status.in_(VISIBLE))).scalars().all()
    return [row for row in rows if (instrument and any(path.get('instrument_id') == instrument for path in row.exposure_paths))
        or (ticker_allowed and (any(isinstance(path.get('ticker'), str) and path['ticker'].upper() == ticker.upper() for path in row.exposure_paths)
            or (isinstance((row.forecast or {}).get('ticker'), str) and row.forecast['ticker'].upper() == ticker.upper())))]


def _latest_review(db, fund, at):
    from services.workspaces.runtime import legacy_portfolio_fund
    legacy = legacy_portfolio_fund(db)
    bound_review = Product.sections["fund_id"].astext == fund
    if legacy and fund == legacy:
        bound_review = or_(bound_review, Product.sections["fund_id"].astext.is_(None))
    review = db.execute(select(Product).where(Product.kind == "book_review", Product.created_at <= at, bound_review)
                        .order_by(Product.created_at.desc()).limit(1)).scalar_one_or_none()
    return {"id": review.id, "title": review.title, "at": review.created_at.isoformat()} if review else None


@router.get("/book")
def book(as_of: str | None = None, fund: str | None = None, include_positions: bool = True,
         snapshot_id: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        fund = fund or default_fund(db)
        fund_node = db.get(Node, fund) if fund else None
        if fund is not None and (fund_node is None or fund_node.kind != "fund"):
            raise HTTPException(404, "Unknown fund")
        funds = [{"id": n.id, "name": n.name, **n.attrs} for n in db.execute(
            select(Node).where(Node.kind == "fund", Node.redirect_to.is_(None)).order_by(Node.name)).scalars()]
        if fund_node is None:
            return {"as_of": at.isoformat(), "positions": [], "funds": funds, "fund": None, "review": None}
        from services.portfolio import read_models
        from services.portfolio.imports import latest_snapshot
        snapshot = read_models.exact_snapshot(db, fund, snapshot_id, at) if snapshot_id and not include_positions else latest_snapshot(db, fund, effective_at=at, knowledge_cutoff=at)
        fund_metadata = {"id": fund_node.id, "name": fund_node.name, **fund_node.attrs}
        if snapshot:
            fund_metadata.update(holdings_scope=snapshot.scope, holdings_as_of=snapshot.effective_at.date().isoformat(), source_url=None)
        if not include_positions:
            accepted = read_models.summary(db, fund, p, at, snapshot_id=snapshot_id, historical=bool(as_of))['snapshot']
            return {'as_of': at.isoformat(), 'positions': [], 'positions_included': False,
                'accepted_snapshot': accepted, 'fund': fund_metadata, 'funds': funds, 'review': _latest_review(db, fund, at)}
        holding_meta = {e.dst: e.attrs for e in edges_as_of(db, kind="holds", src=fund, as_of=at)}
        out = []
        week = db.execute(select(Insight).where(Insight.available_at > at - timedelta(days=7),
                                                Insight.available_at <= at, Insight.status.in_(VISIBLE))).scalars().all()
        from services.insights.watch_history import watches_at
        open_fu, watch_history_unavailable = watches_at(db, at if as_of else None, status="open")
        for pos in positions(db, fund=fund, as_of=at):
            t = pos["ticker"]
            ambiguous = pos.get('ticker_ambiguous', False)
            px = [c for _, c in closes(db, t, at, start=(at - timedelta(days=14)).date())] if not ambiguous else []
            hits = [r for r in week if any(x.get("ticker") == t for x in r.exposure_paths)]
            directions = [finding_direction(r.exposure_paths, t) for r in hits]
            resolved = pos.get('instrument_id') or instrument_id(t)
            meta = holding_meta.get(resolved, {})
            out.append({**pos, "name": pos.get("name", meta.get("name", t)), "asset_class": pos.get("asset_class", meta.get("asset_class")),
                        "source": pos.get("source", meta.get("source")), "estimate": False if pos.get("snapshot_id") else meta.get("estimate", True),
                        "holdings_as_of": pos.get("holdings_as_of", meta.get("holdings_as_of")),
                        "since": str(pos.get("since")) if pos.get("since") else None,
                        "research_identity_warning": 'Ticker-only analytics are withheld because this symbol is ambiguous.' if ambiguous else None,
                        "insights_7d": None if ambiguous else len(hits), **{direction: None if ambiguous else directions.count(direction)
                            for direction in ("up", "down", "neutral", "unknown", "mixed")},
                        # the Book's Day / 5d column (stored closes only; None without prices)
                        "day_move": round(px[-1] / px[-2] - 1, 4) if len(px) >= 2 and px[-2] else None,
                        "move_5d": round(px[-1] / px[-6] - 1, 4) if len(px) >= 6 and px[-6] else None,
                        "theses": [edge.src.split(':', 1)[-1] for edge in edges_as_of(db, kind='about', dst=resolved, as_of=at)],
                        "contested": None if ambiguous else any((r.features or {}).get("contested") for r in hits),
                        "open_followups": None if ambiguous else sum(1 for f in open_fu if t in (f.entities or []) or
                                              any(r.id == f.insight_id for r in hits))})
        review = _latest_review(db, fund, at)
        return {"as_of": at.isoformat(), "positions": out, "funds": funds, "watch_history_unavailable": watch_history_unavailable,
                "fund": fund_metadata,
                "review": review}


@router.get("/book/{ticker}")
def position(ticker: str, as_of: str | None = None, fund: str | None = None, snapshot_id: str | None = None,
             p: Principal = Depends(current_principal)) -> dict:
    at = parse_as_of(as_of)
    if at > now():
        raise HTTPException(422, 'Position knowledge cutoff cannot be in the future')
    with SessionLocal() as db:
        identity = db.get(Node, ticker)
        canonical = ticker.startswith('instrument:') or bool(identity and identity.kind == 'instrument')
        t = ticker if canonical else ticker.upper()
        fund = fund or default_fund(db)
        if fund is not None:
            fund_node = db.get(Node, fund)
            if fund_node is None or fund_node.kind != "fund":
                raise HTTPException(404, "Unknown fund")
        from services.portfolio import imports, read_models
        snapshot = read_models.exact_snapshot(db, fund, snapshot_id, at) if snapshot_id else imports.latest_snapshot(db, fund, at, at) if fund else None
        held = read_models.holding(db, snapshot, t, canonical=canonical) if snapshot else next((x for x in positions(db, fund=fund, as_of=at)
            if x['ticker'] == t or x.get('instrument_id') == t), None)
        resolved_instrument = (held or {}).get("instrument_id") or (t if canonical else instrument_id(t))
        node = db.get(Node, resolved_instrument)
        # Canonical instrument links preserve identity while the accepted
        # ticker continues to drive legacy price, finding and forecast readers.
        declared_ticker = (node.attrs or {}).get("ticker") if node else None
        t = (held or {}).get("ticker") or declared_ticker or t
        ticker_records = list(db.scalars(select(Node.id).where(Node.kind == 'instrument', Node.redirect_to.is_(None),
            func.upper(Node.attrs['ticker'].astext) == t.upper()).limit(2)))
        from db.investment_models import PortfolioPosition
        snapshot_tickers = list(db.scalars(select(PortfolioPosition.instrument_id).where(PortfolioPosition.snapshot_id == snapshot.id,
            func.upper(PortfolioPosition.ticker) == t.upper()).limit(2))) if snapshot else []
        ambiguous = len(ticker_records) > 1 or any(identifier != resolved_instrument for identifier in ticker_records) or len(snapshot_tickers) > 1
        identity_warning = ('This ticker does not uniquely identify the selected instrument. Ticker-only findings and settled forecasts are withheld; use instrument-mapped evidence.' if ambiguous else None)
        rows = sorted(_touching(db, t, at - timedelta(days=90), at, instrument=resolved_instrument, ticker_allowed=not ambiguous), key=sort_key)
        exposure_edges = edges_as_of(db, kind='exposure', dst=resolved_instrument, as_of=at)
        settled = db.execute(select(DecisionLog).where(DecisionLog.ticker == t, DecisionLog.settled_at.is_not(None),
                                                       DecisionLog.settled_at <= at)
                             .order_by(DecisionLog.settled_at.desc()).limit(20)).scalars().all() if not ambiguous else []
        from services.insights.watch_history import watches_at
        cruxes, watch_history_unavailable = watches_at(db, at if as_of else None, status="open", kind=("crux", "falsifier"),
                                                     insight_ids=[r.id for r in rows])
        meta = next((e.attrs for e in edges_as_of(db, kind="holds", src=fund, dst=resolved_instrument, as_of=at)), {}) if fund else {}
        source = snapshot.source_name if snapshot else (held or {}).get('source', meta.get('source'))
        holding_status = 'held' if held else 'not_disclosed' if snapshot and snapshot.scope == 'partial_disclosure' else 'not_held' if snapshot else 'not_reconciled'
        theses = [edge.src for edge in edges_as_of(db, kind='about', dst=resolved_instrument, as_of=at)]
        paths = [{'entity': edge.src, 'ticker': t, 'instrument_id': resolved_instrument, 'fund_id': fund, 'snapshot_id': snapshot.id if snapshot else None,
            'direction': edge.attrs.get('direction'), 'edge_type': edge.attrs.get('edge_type', 'economic'),
            'weight': edge.attrs.get('weight'), 'disclosed': edge.attrs.get('disclosed', False), 'note': edge.attrs.get('note'),
            'theses': theses, 'path': f"{edge.src} -[{edge.attrs.get('direction')}]-> {t}",
            **({'held': held is not None} if holding_status in ('held', 'not_held') else {}),
            'holding_status': holding_status, 'fund_weight': (held or {}).get('weight')}
            for edge in exposure_edges]
        return {"ticker": t, "instrument_id": resolved_instrument,
                "name": (held or {}).get('name') or (node.name if snapshot and node else meta.get('name', t)), "source": source,
                "source_url": source if isinstance(source, str) and source.startswith(("https://", "http://")) else None,
                "sample_holdings": snapshot.sample if snapshot else (held or {}).get('sample', meta.get('sample', False)),
                "holdings_as_of": snapshot.effective_at.date().isoformat() if snapshot else (held or {}).get('holdings_as_of', meta.get('holdings_as_of')),
                "held": held is not None, "weight": (held or {}).get("weight"),
                "snapshot_id": snapshot.id if snapshot else None,
                "holding_status": holding_status,
                "research_identity_warning": identity_warning,
                "theses": theses,
                "exposure": paths,
                "insights": cards(db, rows[:50]),
                "watch_history_unavailable": watch_history_unavailable,
                "cruxes": [{"id": f.id, "kind": f.kind, "text": f.text, "status": f.status} for f in cruxes],
                "settled": [{"insight_id": d.insight_id, "direction": d.direction, "horizon_days": d.horizon_days,
                             "source": d.source, "outcome": d.outcome} for d in settled],
                "no_lab_signal": not any(r.available_at > at - timedelta(days=30) for r in rows)}


@router.get("/exposure/{entity_id}")
def exposure(entity_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        return exposure_paths(db, entity_id, parse_as_of(as_of))
