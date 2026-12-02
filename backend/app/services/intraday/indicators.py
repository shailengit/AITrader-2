"""Small intraday indicators used by the day-trading desk."""
from __future__ import annotations

from typing import Optional

import pandas as pd


def average_true_range(df: pd.DataFrame, period: int = 14) -> Optional[float]:
    if df is None or len(df) < 2:
        return None
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    close = df["Close"].astype(float)
    prev_close = close.shift(1)
    true_range = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    if true_range.empty:
        return None
    return float(true_range.tail(max(period, 1)).mean())
