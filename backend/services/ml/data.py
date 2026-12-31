"""Price panels for finance models.

Sources:
* ``items``     — daily bars ingested by the ``prices`` connector (kind ``price_bar``)
* ``synthetic`` — a seeded multi-asset market with a factor, momentum and
  mean-reversion regimes; for offline tests and demos, never for conclusions
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime

import numpy as np
import pandas as pd


@dataclass
class PricePanel:
    close: pd.DataFrame  # index: date, columns: ticker
    volume: pd.DataFrame
    source: str

    @property
    def tickers(self) -> list[str]:
        return list(self.close.columns)

    def fingerprint(self) -> str:
        h = hashlib.sha256()
        h.update(",".join(self.tickers).encode())
        h.update(str(self.close.index.min()).encode() + str(self.close.index.max()).encode())
        h.update(np.nan_to_num(self.close.to_numpy()).round(6).tobytes())
        return h.hexdigest()[:16]

    def describe(self) -> dict:
        return {
            "source": self.source,
            "tickers": self.tickers,
            "start": str(self.close.index.min().date()) if len(self.close) else None,
            "end": str(self.close.index.max().date()) if len(self.close) else None,
            "days": int(len(self.close)),
            "fingerprint": self.fingerprint(),
        }


class DataError(ValueError):
    pass


def _parse_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)[:10]).date()


def load_from_items(
    tickers: list[str],
    *,
    start: str | date | None = None,
    end: str | date | None = None,
    connection_id: str | None = None,
    min_days: int = 120,
) -> PricePanel:
    """Daily bars from the ``items`` table (written by the ``prices`` connector)."""
    from sqlalchemy import func

    from db.base import SessionLocal
    from db.platform_models import SourceItem

    wanted = [t.upper() for t in tickers]
    db = SessionLocal()
    try:
        q = db.query(SourceItem.meta).filter(SourceItem.kind == "price_bar")
        if connection_id:
            q = q.filter(SourceItem.connection_id == connection_id)
        if wanted:
            q = q.filter(func.upper(SourceItem.meta["ticker"].astext).in_(wanted))
        rows = [m for (m,) in q.all()]
    finally:
        db.close()
    if not rows:
        raise DataError(
            "No price bars found"
            + (f" for {', '.join(wanted)}" if wanted else "")
            + ". Add a 'prices' connection for these tickers under Connectors and sync it, or use source='synthetic'."
        )
    df = pd.DataFrame(rows)
    df["ticker"] = df["ticker"].str.upper()
    df["date"] = pd.to_datetime(df["date"])
    price_col = "adj_close" if "adj_close" in df and df["adj_close"].notna().mean() > 0.9 else "close"
    df[price_col] = pd.to_numeric(df[price_col], errors="coerce")
    df["volume"] = pd.to_numeric(df.get("volume"), errors="coerce")
    df = df.dropna(subset=[price_col]).drop_duplicates(["date", "ticker"], keep="last")
    close = df.pivot(index="date", columns="ticker", values=price_col).sort_index()
    volume = df.pivot(index="date", columns="ticker", values="volume").reindex_like(close)
    s, e = _parse_date(start), _parse_date(end)
    if s:
        close, volume = close[close.index.date >= s], volume[volume.index.date >= s]
    if e:
        close, volume = close[close.index.date <= e], volume[volume.index.date <= e]
    missing = [t for t in wanted if t not in close.columns]
    if missing:
        raise DataError(f"No price bars for {', '.join(missing)}; sync them with the prices connector first.")
    close = close.ffill(limit=3)
    if len(close) < min_days:
        raise DataError(f"Only {len(close)} trading days available; need at least {min_days}.")
    return PricePanel(close=close, volume=volume.fillna(0), source="items")


def synthetic_panel(
    tickers: list[str] | None = None,
    *,
    days: int = 1500,
    seed: int = 7,
    start: str = "2020-01-01",
) -> PricePanel:
    """A reproducible market: one common factor, idiosyncratic noise, and a weak
    time-varying momentum signal, so models have something real-ish to find."""
    tickers = [t.upper() for t in (tickers or ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH"])]
    rng = np.random.default_rng(seed)
    n = len(tickers)
    dates = pd.bdate_range(start, periods=days)
    market = rng.normal(0.0003, 0.011, days)
    betas = rng.uniform(0.6, 1.4, n)
    vol = rng.uniform(0.012, 0.025, n)
    rets = np.zeros((days, n))
    regime = np.sign(np.sin(np.arange(days) / 90.0))  # alternating momentum / reversal regimes
    for t in range(days):
        trailing = rets[max(0, t - 20) : t].sum(axis=0) if t else np.zeros(n)
        signal = 0.04 * regime[t] * trailing / (np.sqrt(20) * vol)
        rets[t] = betas * market[t] + rng.normal(0, vol) + signal * vol * 0.25
    close = pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=dates, columns=tickers)
    volume = pd.DataFrame(rng.lognormal(13, 0.4, (days, n)) * (1 + np.abs(rets) * 20), index=dates, columns=tickers)
    return PricePanel(close=close, volume=volume, source=f"synthetic(seed={seed})")


def load_panel(
    source: str,
    tickers: list[str],
    *,
    start=None,
    end=None,
    connection_id: str | None = None,
    seed: int = 7,
) -> PricePanel:
    if source == "synthetic":
        return synthetic_panel(tickers or None, seed=seed)
    if source == "items":
        return load_from_items(tickers, start=start, end=end, connection_id=connection_id)
    raise DataError(f"Unknown data source '{source}' (use 'items' or 'synthetic')")
