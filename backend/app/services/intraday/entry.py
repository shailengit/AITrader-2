"""Opening-range breakout with a bar-close trigger.

The range is the first N minutes of the session. A bar triggers only when its
CLOSE clears the range high inside the entry window; a wick through the level is
not a trigger, and the first qualifying bar wins.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Optional

import pandas as pd


@dataclass(frozen=True)
class OrbState:
    or_high: float
    or_low: float
    triggered: bool
    trigger_price: Optional[float] = None
    trigger_time: Optional[str] = None


def _timestamps(df: pd.DataFrame) -> pd.Series:
    """Accept either a `Date` column (tests) or a DatetimeIndex (DataService)."""
    if "Date" in df.columns:
        return pd.to_datetime(df["Date"])
    return pd.Series(pd.to_datetime(df.index), index=df.index)


def opening_range(df: pd.DataFrame, minutes: int = 15) -> tuple[float, float]:
    ts = _timestamps(df)
    if ts.empty:
        return 0.0, 0.0
    session = ts.iloc[0].date()
    start = pd.Timestamp.combine(session, time(9, 30))
    end = start + pd.Timedelta(minutes=minutes)
    window = df[(ts >= start) & (ts < end)]
    if window.empty:
        return 0.0, 0.0
    return float(window["High"].max()), float(window["Low"].min())


def detect_trigger(
    df: pd.DataFrame,
    *,
    minutes: int = 15,
    entry_end: str = "15:30",
) -> OrbState:
    ts = _timestamps(df)
    if ts.empty:
        return OrbState(or_high=0.0, or_low=0.0, triggered=False)

    session = ts.iloc[0].date()
    or_start = pd.Timestamp.combine(session, time(9, 30))
    or_end = or_start + pd.Timedelta(minutes=minutes)
    entry_cutoff = pd.Timestamp.combine(session, time.fromisoformat(entry_end))

    or_bars = df[(ts >= or_start) & (ts < or_end)]
    if or_bars.empty:
        return OrbState(or_high=0.0, or_low=0.0, triggered=False)
    or_high = float(or_bars["High"].max())
    or_low = float(or_bars["Low"].min())

    candidates = df[(ts >= or_end) & (ts <= entry_cutoff)]
    for position, (_, bar) in enumerate(candidates.iterrows()):
        if float(bar["Close"]) > or_high:
            index = candidates.index[position]
            return OrbState(
                or_high=or_high,
                or_low=or_low,
                triggered=True,
                trigger_price=float(bar["Close"]),
                trigger_time=ts.loc[index].strftime("%H:%M"),
            )

    return OrbState(or_high=or_high, or_low=or_low, triggered=False)
