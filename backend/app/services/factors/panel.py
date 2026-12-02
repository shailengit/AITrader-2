"""Cross-sectional IC bench over a materialised factor panel."""
from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd  # noqa: F401  (type hints / callers)


def forward_returns(closes: pd.DataFrame, horizon: int = 5) -> pd.DataFrame:
    return closes.shift(-horizon) / closes - 1.0


def ic_series(factor: pd.DataFrame, forward: pd.DataFrame) -> pd.Series:
    """Spearman rank correlation across tickers, one value per date."""
    dates = factor.index.intersection(forward.index)
    values: Dict[object, float] = {}
    for day in dates:
        f = factor.loc[day]
        r = forward.loc[day]
        mask = f.notna() & r.notna()
        if int(mask.sum()) < 3:
            values[day] = np.nan
            continue
        if f[mask].nunique() < 2 or r[mask].nunique() < 2:
            values[day] = np.nan
            continue
        values[day] = float(f[mask].corr(r[mask], method="spearman"))
    return pd.Series(values).sort_index()


def ic_summary(ic: pd.Series) -> Dict[str, float]:
    clean = ic.dropna()
    if clean.empty:
        return {"ic_mean": 0.0, "ic_std": 0.0, "icir": 0.0, "n": 0}
    mean = float(clean.mean())
    std = float(clean.std())
    return {
        "ic_mean": round(mean, 6),
        "ic_std": round(std, 6),
        "icir": round(mean / std, 6) if std > 0 else 0.0,
        "n": int(clean.shape[0]),
    }
