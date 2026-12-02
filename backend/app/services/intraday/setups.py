"""Daily setup detection over OHLCV bars (ascending by date).

These are entries for the *next* session; the intraday desk adds the opening-range
trigger on top. Every function returns ``None`` when the frame is too short or
the rule does not fire — never a bare bool.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pandas as pd


@dataclass(frozen=True)
class SetupHit:
    ticker: str
    setup: str
    score: float
    trigger_price: float
    metadata: Dict[str, float] = field(default_factory=dict)


def _closes(df: pd.DataFrame) -> pd.Series:
    return df["Close"].astype(float)


def breakout_20d(df: pd.DataFrame, lookback: int = 20) -> Optional[SetupHit]:
    closes = _closes(df)
    if len(closes) < lookback + 1:
        return None
    prior_high = float(closes.iloc[-(lookback + 1):-1].max())
    last = float(closes.iloc[-1])
    if last <= prior_high:
        return None
    return SetupHit(
        ticker="",
        setup="breakout_20d",
        score=last / prior_high - 1.0,
        trigger_price=last,
        metadata={"prior_high": prior_high},
    )


def bull_flag(
    df: pd.DataFrame,
    run_window: int = 10,
    flag_window: int = 5,
    min_run: float = 0.10,
    max_range: float = 0.05,
) -> Optional[SetupHit]:
    closes = _closes(df)
    if len(closes) < run_window + flag_window:
        return None
    run_start = float(closes.iloc[-(run_window + flag_window)])
    run_end = float(closes.iloc[-(flag_window + 1)])
    if run_start <= 0:
        return None
    gain = run_end / run_start - 1.0
    flag = closes.iloc[-flag_window:]
    mean = float(flag.mean())
    if mean <= 0:
        return None
    spread = (float(flag.max()) - float(flag.min())) / mean
    if gain < min_run or spread > max_range:
        return None
    return SetupHit(
        ticker="",
        setup="bull_flag",
        score=gain,
        trigger_price=float(closes.iloc[-1]),
        metadata={"run": gain, "flag_spread": spread},
    )


def reclaim_ma20(df: pd.DataFrame, period: int = 20) -> Optional[SetupHit]:
    closes = _closes(df)
    if len(closes) < period + 1:
        return None
    prev_close = float(closes.iloc[-2])
    last = float(closes.iloc[-1])
    prev_sma = float(closes.iloc[-(period + 1):-1].mean())
    cur_sma = float(closes.iloc[-period:].mean())
    if not (prev_close < prev_sma and last > cur_sma):
        return None
    return SetupHit(
        ticker="",
        setup="reclaim_ma20",
        score=last / cur_sma - 1.0,
        trigger_price=last,
        metadata={"ma20": cur_sma},
    )


def oversold_rsi(
    df: pd.DataFrame, period: int = 14, threshold: float = 30.0
) -> Optional[SetupHit]:
    closes = _closes(df)
    if len(closes) < period + 1:
        return None
    delta = closes.diff()
    gains = delta.clip(lower=0)
    losses = (-delta).clip(lower=0)
    avg_gain = gains.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    if pd.isna(avg_gain.iloc[-1]) or pd.isna(avg_loss.iloc[-1]):
        return None

    gain = float(avg_gain.iloc[-1])
    loss = float(avg_loss.iloc[-1])
    if loss == 0:
        rsi = 100.0 if gain > 0 else 50.0
    else:
        rs = gain / loss
        rsi = 100.0 - 100.0 / (1.0 + rs)
    if rsi >= threshold:
        return None
    return SetupHit(
        ticker="",
        setup="oversold_rsi",
        score=(threshold - rsi) / threshold,
        trigger_price=float(closes.iloc[-1]),
        metadata={"rsi": rsi},
    )


def scan_daily(ticker: str, df: pd.DataFrame) -> List[SetupHit]:
    hits: List[SetupHit] = []
    for detector in (breakout_20d, bull_flag, reclaim_ma20, oversold_rsi):
        hit = detector(df)
        if hit is not None:
            hits.append(
                SetupHit(
                    ticker=ticker.upper(),
                    setup=hit.setup,
                    score=hit.score,
                    trigger_price=hit.trigger_price,
                    metadata=hit.metadata,
                )
            )
    return hits
