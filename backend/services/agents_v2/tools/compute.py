"""``compute`` (12): derived figures. Handlers fetch point-in-time inputs; the maths is in pure operators."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import Insight
from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.agents_v2.tools.market import benchmark_for
from services.features import embeddings
from services.features import operators as op
from services.features.prices import closes
from services.kg.queries import positions
from services.workflow.clock import parse_dt

C = dict(family="compute", provider="pure operators over the point-in-time stores", as_of_aware=True, evidence=True)


def _series(ticker: str, ctx: ToolContext, days: int = 400):
    with SessionLocal() as db:
        return closes(db, ticker, ctx.as_of, start=(ctx.as_of - timedelta(days=days)).date())


def _abstain(res: dict) -> None:
    if isinstance(res, dict) and res.get("abstain"):
        raise ToolError(res["abstain"], code="no_data", retry="later")


class ARReq(Req):
    ticker: str
    event_date: str
    window: list[int] = Field(default_factory=lambda: [0, 1], min_length=2, max_length=2)


@tool("compute_abnormal_return", request=ARReq, description="Market-model abnormal return (CAR, t-stat) for a ticker "
      "around an event day against its benchmark. Strictly point-in-time; abstains when the window is not visible.", **C)
def compute_abnormal_return(ctx: ToolContext, req: ARReq):
    bench = benchmark_for(req.ticker)
    res = op.abnormal_return(_series(req.ticker, ctx), _series(bench, ctx), parse_dt(req.event_date).date(),
                             tuple(req.window))
    _abstain(res)
    return ToolResult(data={**res, "ticker": req.ticker.upper(), "benchmark": bench},
                      provenance=ctx.prov("price_bars", subject=req.ticker, method=f"market model vs {bench}"))


class VolReq(Req):
    ticker: str
    window: int = Field(default=20, ge=5, le=252)


@tool("compute_volatility", request=VolReq, description="Annualised realised volatility over the last N sessions "
      "visible as of the clock. Not implied volatility.", **C)
def compute_volatility(ctx: ToolContext, req: VolReq):
    v = op.volatility([c for _, c in _series(req.ticker, ctx, req.window * 3)], req.window)
    if v is None:
        raise ToolError("not enough sessions", code="no_data", retry="later")
    return ToolResult(data={"ticker": req.ticker.upper(), "vol_annualised": v, "window": req.window},
                      provenance=ctx.prov("price_bars", subject=req.ticker, method="std of daily returns × √252"))


class FactorReq(Req):
    ticker: str
    factors: list[str] = Field(default_factory=lambda: ["QQQ", "SOXX"], max_length=6)
    window: int = Field(default=120, ge=40, le=500)


@tool("compute_factor_exposure", request=FactorReq, description="OLS betas of a ticker's daily returns on factor ETFs "
      "(e.g. QQQ, SOXX) over a window. Exposure, not attribution.", **C)
def compute_factor_exposure(ctx: ToolContext, req: FactorReq):
    y = _series(req.ticker, ctx, req.window * 2)
    fs = {f: dict(_series(f, ctx, req.window * 2)) for f in req.factors}
    days = [d for d, _ in y if all(d in fs[f] for f in req.factors)][-req.window:]
    yd = dict(y)
    ry = op.returns([yd[d] for d in days])
    res = op.factor_exposure(ry, {f: op.returns([fs[f][d] for d in days]) for f in req.factors})
    _abstain(res)
    return ToolResult(data=res, provenance=ctx.prov("price_bars", subject=req.ticker, method="OLS on daily returns"))


class CorrReq(Req):
    tickers: list[str] = Field(min_length=2, max_length=12)
    window: int = Field(default=60, ge=20, le=500)


@tool("compute_correlation", request=CorrReq, description="Correlation matrix of daily returns for tickers over a "
      "window, on common sessions only.", **C)
def compute_correlation(ctx: ToolContext, req: CorrReq):
    ser = {t: dict(_series(t, ctx, req.window * 2)) for t in req.tickers}
    common = sorted(set.intersection(*[set(s) for s in ser.values()]))[-req.window - 1:]
    if len(common) < 20:
        raise ToolError("fewer than 20 common sessions", code="no_data", retry="later")
    return ToolResult(data=op.correlation({t: op.returns([ser[t][d] for d in common]) for t in req.tickers}),
                      provenance=ctx.prov("price_bars", method="Pearson on daily returns"))


class AttrReq(Req):
    as_of: str | None = None
    fund_id: str | None = None
    period: int = Field(default=20, ge=1, le=260, description="sessions")


@tool("compute_book_attribution", request=AttrReq, description="Contribution of each position to the book's return over "
      "the last N sessions (weights from the fund graph; missing weights reported, not imputed).", **C)
def compute_book_attribution(ctx: ToolContext, req: AttrReq):
    with SessionLocal() as db:
        from services.kg.queries import default_fund
        from services.portfolio.imports import require_fund
        fund_id = req.fund_id or default_fund(db)
        fund = require_fund(db, fund_id)
        pos = positions(db, fund=fund_id, as_of=ctx.as_of)
        benchmark = (fund.attrs or {}).get("benchmark_ticker")
    weights = {p["ticker"]: p["weight"] for p in pos if p.get("weight") is not None}
    rets, windows = {}, set()
    for t in weights:
        s = _series(t, ctx, req.period * 3)
        if len(s) > req.period and s[-1 - req.period][1]:
            rets[t] = s[-1][1] / s[-1 - req.period][1] - 1
            windows.add((s[-1 - req.period][0], s[-1][0]))
    b = _series(benchmark, ctx, req.period * 3) if benchmark else []
    compatible_window = len(b) > req.period and windows == {(b[-1 - req.period][0], b[-1][0])}
    bench = b[-1][1] / b[-1 - req.period][1] - 1 if compatible_window and b[-1 - req.period][1] else None
    res = op.book_attribution(weights, rets, bench)
    res["fund_id"] = fund_id
    res["benchmark"] = benchmark
    res["limitations"] = ["Snapshot contribution estimate; excludes trades, cash flows, fees and total-return adjustments",
                          "Price and FX coverage is not reconciled; this is not official fund performance"]
    if bench is None:
        res["limitations"].append("Benchmark comparison unavailable: configure the fund benchmark and eligible prices")
    res["unweighted_positions"] = [p["ticker"] for p in pos if p.get("weight") is None]
    return ToolResult(data=res, provenance=ctx.prov("fund graph + price_bars", method="weight × period return"))


@tool("compute_exposure_by_theme", request=AttrReq, description="Book weight by thesis/theme (via thesis 'about' links) "
      "as of the clock. Unweighted positions are listed separately.", **C)
def compute_exposure_by_theme(ctx: ToolContext, req: AttrReq):
    from services.kg.queries import theses_for_ticker

    with SessionLocal() as db:
        pos = positions(db, fund=req.fund_id, as_of=ctx.as_of)
        weights = {p["ticker"]: p.get("weight") or 0.0 for p in pos}
        themes = {t: [x.split(":", 1)[1] for x in theses_for_ticker(db, t, ctx.as_of)] or ["unmapped"] for t in weights}
    return ToolResult(data=op.exposure_by_theme(weights, themes), provenance=ctx.prov("fund graph", method="sum of weights"))


class KpiReq(Req):
    series: str
    reported: float
    estimate: float


@tool("compute_kpi_delta", request=KpiReq, description="Reported vs estimate delta (absolute, %, beat/miss) for one KPI; "
      "inputs may be prev:ev-… references. Pure arithmetic.", **C)
def compute_kpi_delta(ctx: ToolContext, req: KpiReq):
    return ToolResult(data={"series": req.series, **op.kpi_delta(req.reported, req.estimate)},
                      provenance=ctx.prov("operator", method="reported - estimate"))


class NovReq(Req):
    text_or_ev_id: str = Field(max_length=2000)
    window_days: int = Field(default=90, ge=7, le=365)


@tool("compute_novelty", request=NovReq, description="Novelty of a text (or an evidence quote) against verified insights "
      "of the last N days: 1 - max cosine similarity. 1 = new, 0 = already covered.", **C)
def compute_novelty(ctx: ToolContext, req: NovReq):
    text = req.text_or_ev_id
    if text.startswith("ev-"):
        from services.evidence import store as evidence

        with SessionLocal() as db:
            ev = evidence.get(db, text)
            text = str(ev.value) if ev else text
    with SessionLocal() as db:
        prior = db.execute(select(Insight.claim).where(Insight.available_at <= ctx.as_of,
                                                       Insight.available_at >= ctx.as_of - timedelta(days=req.window_days))
                           ).scalars().all()
    v = embeddings.embed([text])[0]
    nov = embeddings.novelty(v, embeddings.embed(prior)) if prior else 1.0
    return ToolResult(data={"novelty": nov, "compared": len(prior)}, provenance=ctx.prov("embeddings",
                                                                                         method=embeddings.model_name()))


class CorrobReq(Req):
    story_id: str


@tool("compute_corroboration", request=CorrobReq, description="Independent sources (distinct hosts) in a story as of the "
      "clock. Corroboration count, not credibility.", **C)
def compute_corroboration(ctx: ToolContext, req: CorrobReq):
    from services.insights.stories import host, members

    with SessionLocal() as db:
        items = [m for m in members(db, req.story_id) if m.available_at and m.available_at <= ctx.as_of]
    return ToolResult(data={"independent_sources": op.corroboration(host(i.url) for i in items), "items": len(items)},
                      provenance=ctx.prov("stories", subject=req.story_id))


class TrendReq(Req):
    theme: str
    labs: list[str] | None = None


@tool("compute_trend_z", request=TrendReq, description="z-score of this week's insight count for a theme/type against "
      "the previous 12 weeks (radar rule: z ≥ 2 across ≥ 2 labs).", **C)
def compute_trend_z(ctx: ToolContext, req: TrendReq):
    weeks = op.weekly_windows(ctx.as_of, 13)
    counts, labs_now = [], set()
    with SessionLocal() as db:
        for lo, hi in weeks:
            rows = db.execute(select(Insight).where(Insight.available_at > lo, Insight.available_at <= hi,
                                                    (Insight.type == req.theme) | Insight.themes.contains([req.theme]))
                              ).scalars().all()
            if req.labs:
                rows = [r for r in rows if set(req.labs) & set(r.entities)]
            counts.append(len(rows))
            if hi == weeks[-1][1]:
                labs_now = {e for r in rows for e in r.entities if e.startswith("lab:")}
    z = op.trend_z(counts)
    return ToolResult(data={"theme": req.theme, "weekly": counts, "z": z, "labs_this_week": sorted(labs_now),
                            "radar": bool(z is not None and z >= 2 and len(labs_now) >= 2)},
                      provenance=ctx.prov("insight store", method="weekly counts, z vs 12 weeks"))


class CmpReq(Req):
    model_a: dict[str, Any]
    model_b: dict[str, Any]
    eval_suite: list[str] = Field(default_factory=lambda: ["score", "usd_per_mtok", "context"])


@tool("compute_model_compare", request=CmpReq, description="Side-by-side deltas for two models on given metrics "
      "(benchmark score, price per Mtok, context). Inputs come from evidence; no lookups.", **C)
def compute_model_compare(ctx: ToolContext, req: CmpReq):
    return ToolResult(data=op.model_compare(req.model_a, req.model_b, req.eval_suite), provenance=ctx.prov("operator"))


class StatsReq(Req):
    values: list[float] | dict[str, list[float]]
    kind: str = Field(description="describe | regress | spearman | permutation")


@tool("compute_statistics", request=StatsReq, description="Statistics over values passed by reference: describe, regress "
      "(y on x), spearman, permutation test (a vs b). No data access.", **C)
def compute_statistics(ctx: ToolContext, req: StatsReq):
    v = req.values
    if req.kind == "describe":
        data = op.describe(v if isinstance(v, list) else v["values"])
    elif req.kind in ("regress", "spearman", "permutation"):
        if not isinstance(v, dict):
            raise ToolError("pass {x, y} or {a, b}", code="invalid_args", retry="change_request")
        data = op.regress(v["y"], v["x"]) if req.kind == "regress" else op.spearman(v["a"], v["b"]) \
            if req.kind == "spearman" else op.permutation_test(v["a"], v["b"])
    else:
        raise ToolError(f"unknown kind {req.kind}", code="invalid_args", retry="change_request")
    return ToolResult(data=data, provenance=ctx.prov("operator", method=req.kind))
