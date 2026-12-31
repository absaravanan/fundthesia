"""Leak-free daily features and forward-return targets on a (date, ticker) panel.

Every feature at date t uses data up to and including t; the target is the
return from t to t+horizon. Walk-forward splits then purge ``horizon`` days
between train and test so overlapping targets never leak.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from services.ml.data import PricePanel

FEATURE_SETS: dict[str, list[str]] = {
    "momentum": ["ret_1", "ret_5", "ret_21", "mom_63", "mom_126"],
    "technical": ["ret_1", "ret_5", "ret_21", "mom_63", "vol_21", "rsi_14", "ma_ratio_50", "volume_z_21"],
    "full": [
        "ret_1", "ret_5", "ret_21", "mom_63", "mom_126", "vol_21", "vol_63", "rsi_14",
        "ma_ratio_50", "ma_ratio_200", "volume_z_21", "mkt_ret_5", "beta_63", "xs_rank_21",
    ],
}


def _rsi(close: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    diff = close.diff()
    up = diff.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    down = (-diff.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / down.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def compute_features(panel: PricePanel) -> dict[str, pd.DataFrame]:
    c = panel.close
    r = np.log(c).diff()
    mkt = r.mean(axis=1)
    feats: dict[str, pd.DataFrame] = {
        "ret_1": r,
        "ret_5": r.rolling(5).sum(),
        "ret_21": r.rolling(21).sum(),
        "mom_63": r.rolling(63).sum() - r.rolling(5).sum(),
        "mom_126": r.rolling(126).sum() - r.rolling(21).sum(),
        "vol_21": r.rolling(21).std() * np.sqrt(252),
        "vol_63": r.rolling(63).std() * np.sqrt(252),
        "rsi_14": _rsi(c) / 100.0,
        "ma_ratio_50": c / c.rolling(50).mean() - 1,
        "ma_ratio_200": c / c.rolling(200).mean() - 1,
        "volume_z_21": (np.log1p(panel.volume) - np.log1p(panel.volume).rolling(21).mean())
        / np.log1p(panel.volume).rolling(21).std(),
        "mkt_ret_5": pd.DataFrame({t: mkt.rolling(5).sum() for t in c.columns}),
        "xs_rank_21": r.rolling(21).sum().rank(axis=1, pct=True),
    }
    cov = r.rolling(63).cov(pd.DataFrame({t: mkt for t in c.columns}))
    feats["beta_63"] = cov / mkt.rolling(63).var().to_numpy()[:, None]
    return feats


@dataclass
class Dataset:
    X: pd.DataFrame  # MultiIndex (date, ticker)
    y: pd.Series  # forward log return over horizon
    fwd_ret: pd.Series  # same as y, kept for backtests even for classification
    features: list[str]
    horizon: int

    @property
    def dates(self) -> pd.DatetimeIndex:
        return pd.DatetimeIndex(sorted(self.X.index.get_level_values(0).unique()))


def build_dataset(panel: PricePanel, *, feature_set: str | list[str] = "technical", horizon: int = 5) -> Dataset:
    names = FEATURE_SETS.get(feature_set) if isinstance(feature_set, str) else list(feature_set)
    if not names:
        raise ValueError(f"Unknown feature set '{feature_set}'. Options: {', '.join(FEATURE_SETS)}")
    all_feats = compute_features(panel)
    unknown = [n for n in names if n not in all_feats]
    if unknown:
        raise ValueError(f"Unknown features: {', '.join(unknown)}")
    logp = np.log(panel.close)
    fwd = logp.shift(-horizon) - logp
    frames = {n: all_feats[n].stack(future_stack=True) for n in names}
    X = pd.DataFrame(frames)
    X.index.names = ["date", "ticker"]
    y = fwd.stack(future_stack=True).reindex(X.index)
    mask = X.notna().all(axis=1) & y.notna() & np.isfinite(X).all(axis=1)
    X, y = X[mask], y[mask]
    if len(X) < 200:
        raise ValueError(f"Only {len(X)} usable rows after warm-up; use more history or fewer long-window features.")
    return Dataset(X=X, y=y, fwd_ret=y.copy(), features=names, horizon=horizon)


def walk_forward_splits(
    dates: pd.DatetimeIndex, *, n_folds: int = 5, min_train_days: int = 252, gap: int = 5
) -> list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]]:
    """Expanding-window splits with a purge gap (>= target horizon) before each test block."""
    n = len(dates)
    if n < min_train_days + gap + n_folds * 20:
        raise ValueError(f"Not enough history ({n} days) for {n_folds} folds after {min_train_days} training days.")
    test_len = (n - min_train_days - gap) // n_folds
    out = []
    for k in range(n_folds):
        test_start = min_train_days + gap + k * test_len
        test_end = n if k == n_folds - 1 else test_start + test_len
        train = dates[: test_start - gap]
        test = dates[test_start:test_end]
        out.append((train, test))
    return out
