"""``data.market`` (4): prices and benchmarks from the price panel (prices connector), as-of."""

from __future__ import annotations

from datetime import timedelta

from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.features.prices import closes
from services.workflow.clock import parse_dt

BENCHMARKS = {".HK": "3033.HK", ".KS": "EWY", ".T": "EWJ", ".DE": "EXV3.DE", ".SS": "KWEB", ".SZ": "KWEB"}
SEMIS = {"NVDA", "AMD", "AVGO", "MU", "TSM", "ASML", "MRVL", "LITE", "ANET", "SMCI", "000660.KS", "SNDK", "SIMO"}
D = dict(family="data", provider="prices connector (price_bars)", as_of_aware=True, evidence=True)


def benchmark_for(ticker: str) -> str:
    t = ticker.upper()
    for suf, b in BENCHMARKS.items():
        if t.endswith(suf):
            return b
    return "SOXX" if t in SEMIS else "QQQ"


class PricesReq(Req):
    tickers: list[str] = Field(max_length=20)
    start: str
    end: str | None = None
    field: str = "close_adj"


@tool("data_market_prices", request=PricesReq, description="Daily adjusted closes for tickers between start and end, "
      "point-in-time (a close is visible after its session). Not for fundamentals or news.", **D)
def data_market_prices(ctx: ToolContext, req: PricesReq):
    start = parse_dt(req.start).date()
    out = {}
    with SessionLocal() as db:
        for t in req.tickers:
            rows = closes(db, t, ctx.as_of, start=start)
            if req.end:
                rows = [r for r in rows if r[0] <= parse_dt(req.end).date()]
            out[t.upper()] = [{"date": d.isoformat(), "close": c} for d, c in rows]
    if not any(out.values()):
        raise ToolError("no prices visible for these tickers in the window", code="no_data", retry="later")
    last = max((v[-1]["date"] for v in out.values() if v), default=None)
    return ToolResult(data=out, provenance=ctx.prov("prices", view=f"{req.start}..{req.end or 'as_of'}",
                                                    available_at=last, method="adjusted close"))


class BenchReq(Req):
    ticker: str


@tool("data_market_benchmark", request=BenchReq, description="The benchmark used to compute abnormal returns for a "
      "ticker (QQQ, SOXX, Hang Seng Tech, STOXX tech, EWY/EWJ). No prices; use data_market_prices.",
      **{**D, "evidence": False})
def data_market_benchmark(ctx: ToolContext, req: BenchReq):
    return ToolResult(data={"ticker": req.ticker.upper(), "benchmark": benchmark_for(req.ticker)},
                      provenance=ctx.prov("benchmark map", method="ARCHITECTURE §4.1 by market"))


class SnapReq(Req):
    tickers: list[str] = Field(max_length=30)


SHARES_CONCEPTS = ("dei:EntityCommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding",
                   "CommonStockSharesOutstanding", "us-gaap:CommonStockSharesOutstanding")


def _market_cap(db, ticker: str, close: float, as_of) -> tuple[float | None, str | None]:
    """Stored market cap feature (as-of) if any, else as-filed shares outstanding × close; None if neither."""
    from db.data_models import Feature, Fundamental

    f = db.execute(select(Feature).where(Feature.entity == ticker, Feature.name == "market_cap",
                                         Feature.available_at <= as_of, Feature.value.is_not(None))
                   .order_by(Feature.as_of.desc()).limit(1)).scalar_one_or_none()
    if f is not None:
        return float(f.value), "feature:market_cap"
    sh = db.execute(select(Fundamental).where(Fundamental.ticker == ticker, Fundamental.concept.in_(SHARES_CONCEPTS),
                                              Fundamental.filed_at <= as_of)
                    .order_by(Fundamental.period_end.desc(), Fundamental.filed_at.desc()).limit(1)).scalar_one_or_none()
    if sh is not None:
        return float(sh.value) * close, f"shares outstanding ({sh.form or 'filing'} {sh.period_end}) x close"
    return None, None


@tool("data_market_snapshot", request=SnapReq, description="Last visible close, 1-day / 5-day / 20-day change, 20-day "
      "realised volatility (annualised) and market cap (when stored) per ticker as of the clock. Use for context "
      "lines; for event studies use compute_abnormal_return.", **D)
def data_market_snapshot(ctx: ToolContext, req: SnapReq):
    import math

    out, gaps = {}, []
    with SessionLocal() as db:
        for t in req.tickers:
            tk = t.upper()
            rows = closes(db, tk, ctx.as_of, start=(ctx.as_of - timedelta(days=45)).date())
            if len(rows) < 2:
                out[tk] = None
                gaps.append({"ticker": tk, "reason": "fewer than 2 visible closes"})
                continue
            px = [c for _, c in rows]
            last = px[-1]

            def chg(n: int, px: list[float] = px, last: float = last) -> float | None:
                return round(100 * (last / px[-1 - n] - 1), 2) if len(px) > n else None

            rets = [math.log(px[i] / px[i - 1]) for i in range(max(1, len(px) - 20), len(px))]
            vol = None
            if len(rets) >= 5:
                mu = sum(rets) / len(rets)
                vol = round(100 * math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(252), 2)
            cap, cap_src = _market_cap(db, tk, last, ctx.as_of)
            if cap is None:
                gaps.append({"ticker": tk, "field": "market_cap", "reason": "no stored market cap or shares count"})
            out[tk] = {"date": rows[-1][0].isoformat(), "close": last, "chg_1d_pct": chg(1), "chg_5d_pct": chg(5),
                       "chg_20d_pct": chg(20) if len(px) > 20 else round(100 * (last / px[0] - 1), 2),
                       "vol_20d_ann_pct": vol, "market_cap": round(cap, 0) if cap else None,
                       "market_cap_source": cap_src}
    return ToolResult(data={"tickers": out, "coverage_gaps": gaps}, provenance=ctx.prov("prices", view="snapshot"))


class CalReq(Req):
    tickers: list[str] = Field(max_length=30)
    days_ahead: int = Field(default=14, ge=1, le=90)


@tool("data_market_calendar", request=CalReq, description="Known upcoming catalysts for tickers (earnings dates stored "
      "as features, follow-ups due). Returns a coverage gap when no calendar source is configured.", **D)
def data_market_calendar(ctx: ToolContext, req: CalReq):
    from db.data_models import Feature
    from db.insight_models import FollowUp

    end = ctx.as_of + timedelta(days=req.days_ahead)
    with SessionLocal() as db:
        ev = db.execute(select(Feature).where(Feature.name == "next_earnings_date",
                                              Feature.entity.in_([t.upper() for t in req.tickers]),
                                              Feature.available_at <= ctx.as_of)).scalars().all()
        fus = db.execute(select(FollowUp).where(FollowUp.status == "open", FollowUp.due_at <= end)).scalars().all()
    items = [{"ticker": f.entity, "event": "earnings", "date": (f.value_json or {}).get("date")} for f in ev]
    items += [{"event": "follow_up_due", "text": f.text[:160], "date": f.due_at.date().isoformat()} for f in fus]
    gaps = [] if ev else [{"source": "earnings calendar", "reason": "no calendar source configured; not evidence of absence"}]
    return ToolResult(data={"events": items, "coverage_gaps": gaps}, provenance=ctx.prov("calendar"))
