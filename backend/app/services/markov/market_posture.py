"""Market posture — breadth, follow-through days, distribution days, top risk.

Pure functions over price series. The service feeds them a panel built from
`sp1500_1d`; nothing here touches the database or the clock.

Rules follow the O'Neil/IBD definitions the trading-skills repos encode:
  * distribution day: index closes down >= 0.2% on higher volume than the prior day;
  * follow-through day: day 4+ after a rally low, index up >= 1.5% on higher volume.
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import pandas as pd

DISTRIBUTION_THRESHOLD = -0.002
FOLLOW_THROUGH_MIN_GAIN = 0.015


def pct_above_ma(panel: Dict[str, pd.Series], window: int = 20) -> float:
    eligible = 0
    above = 0
    for closes in panel.values():
        if closes is None or len(closes) < window:
            continue
        eligible += 1
        if float(closes.iloc[-1]) > float(closes.tail(window).mean()):
            above += 1
    return 0.0 if eligible == 0 else 100.0 * above / eligible


def composite_breadth_score(pct20: float, pct50: float, pct200: float) -> float:
    return round(0.4 * pct20 + 0.3 * pct50 + 0.3 * pct200, 2)


def breadth_scores(panel: Dict[str, pd.Series]) -> Tuple[float, float, float, float]:
    pct20 = pct_above_ma(panel, 20)
    pct50 = pct_above_ma(panel, 50)
    pct200 = pct_above_ma(panel, 200)
    return pct20, pct50, pct200, composite_breadth_score(pct20, pct50, pct200)


def uptrend_ratio(
    panel: Dict[str, pd.Series], window: int = 50, slope_lookback: int = 5
) -> float:
    eligible = 0
    trending = 0
    for closes in panel.values():
        if closes is None or len(closes) < window + slope_lookback:
            continue
        sma = closes.rolling(window).mean()
        last = float(closes.iloc[-1])
        ma_now = float(sma.iloc[-1])
        ma_prev = float(sma.iloc[-(1 + slope_lookback)])
        eligible += 1
        if last > ma_now and ma_now > ma_prev:
            trending += 1
    return 0.0 if eligible == 0 else 100.0 * trending / eligible


def distribution_days(
    index_bars: Optional[pd.DataFrame],
    lookback: int = 25,
    threshold: float = DISTRIBUTION_THRESHOLD,
) -> int:
    if index_bars is None or len(index_bars) < 2:
        return 0
    close = index_bars["Close"].astype(float)
    volume = index_bars["Volume"].astype(float)
    is_distribution = (close.pct_change() <= threshold) & (volume > volume.shift(1))
    return int(is_distribution.tail(lookback).fillna(False).sum())


def follow_through_day(
    index_bars: Optional[pd.DataFrame],
    lookback: int = 30,
    min_gain: float = FOLLOW_THROUGH_MIN_GAIN,
) -> Tuple[Optional[object], str]:
    """Return (index label of the FTD, "confirmed" | "none")."""
    if index_bars is None or len(index_bars) < 6:
        return None, "none"
    close = index_bars["Close"].astype(float)
    volume = index_bars["Volume"].astype(float)

    tail = close.tail(lookback)
    low_label = tail.idxmin()
    low_pos = int(close.index.get_loc(low_label))

    for pos in range(low_pos + 4, len(close)):
        gain = float(close.iloc[pos]) / float(close.iloc[pos - 1]) - 1.0
        if gain >= min_gain and float(volume.iloc[pos]) > float(volume.iloc[pos - 1]):
            return close.index[pos], "confirmed"
    return None, "none"


def top_risk(distribution_count: int, breadth_score: float, index_below_ma50: bool) -> float:
    distribution_pressure = min(100.0, distribution_count / 6.0 * 100.0)
    breadth_pressure = max(0.0, 100.0 - breadth_score)
    trend_pressure = 100.0 if index_below_ma50 else 0.0
    return round(
        0.5 * distribution_pressure + 0.3 * breadth_pressure + 0.2 * trend_pressure, 2
    )


def distribution_status(count: int) -> str:
    if count >= 6:
        return "SEVERE"
    if count >= 5:
        return "HIGH"
    if count >= 3:
        return "CAUTION"
    return "NORMAL"


def top_status(score: float) -> str:
    if score >= 60:
        return "HIGH"
    if score >= 35:
        return "ELEVATED"
    return "LOW"
