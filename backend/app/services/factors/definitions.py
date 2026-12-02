"""First tranche of factors (16), all computable from OHLCV alone.

`direction` is metadata for ranking: +1 means a higher value is bullish, -1 means
a lower value is bullish. The function always returns the raw value.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict

import pandas as pd


@dataclass(frozen=True)
class FactorSpec:
    name: str
    family: str
    direction: int
    description: str
    func: Callable[[pd.DataFrame], pd.Series]


def _close(df: pd.DataFrame) -> pd.Series:
    return df["Close"].astype(float)


def _returns(df: pd.DataFrame) -> pd.Series:
    return _close(df).pct_change()


def _rsi(df: pd.DataFrame, period: int = 14) -> pd.Series:
    delta = _close(df).diff()
    gains = delta.clip(lower=0)
    losses = (-delta).clip(lower=0)
    avg_gain = gains.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    rsi = 100.0 - 100.0 / (1.0 + rs)
    rsi = rsi.where(avg_loss > 0, 100.0)          # no losses -> overbought
    flat = (avg_gain == 0) & (avg_loss == 0)
    return rsi.where(~flat, 50.0)


def _true_range(df: pd.DataFrame) -> pd.Series:
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    prev = _close(df).shift(1)
    return pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)


def _drawdown(df: pd.DataFrame, window: int = 60) -> pd.Series:
    close = _close(df)
    rolling_peak = close.rolling(window, min_periods=1).max()
    return close / rolling_peak - 1.0


FACTORS: Dict[str, FactorSpec] = {
    "mom_5": FactorSpec("mom_5", "momentum", 1, "5-session return", lambda df: _close(df).pct_change(5)),
    "mom_20": FactorSpec("mom_20", "momentum", 1, "20-session return", lambda df: _close(df).pct_change(20)),
    "mom_60": FactorSpec("mom_60", "momentum", 1, "60-session return", lambda df: _close(df).pct_change(60)),
    "rsi_14": FactorSpec("rsi_14", "momentum", 1, "Wilder RSI(14)", _rsi),
    "vol_20": FactorSpec("vol_20", "volatility", -1, "20-session return volatility", lambda df: _returns(df).rolling(20).std()),
    "atr_pct_14": FactorSpec(
        "atr_pct_14", "volatility", -1,
        "ATR(14) as a fraction of price",
        lambda df: _true_range(df).rolling(14, min_periods=14).mean() / _close(df),
    ),
    "max_drawdown_60": FactorSpec(
        "max_drawdown_60", "volatility", 1,
        "60-session drawdown from the rolling peak (<= 0)",
        _drawdown,
    ),
    "ret_skew_20": FactorSpec("ret_skew_20", "distribution", 1, "20-session return skew", lambda df: _returns(df).rolling(20).skew()),
    "volume_ratio_5_20": FactorSpec(
        "volume_ratio_5_20", "volume", 1,
        "5-day volume average over the 20-day average",
        lambda df: df["Volume"].astype(float).rolling(5).mean() / df["Volume"].astype(float).rolling(20).mean(),
    ),
    "turnover_change_5": FactorSpec(
        "turnover_change_5", "volume", 1,
        "Change in 5-day volume versus the 60-day average",
        lambda df: df["Volume"].astype(float).rolling(5).mean() / df["Volume"].astype(float).rolling(60).mean() - 1.0,
    ),
    "price_to_ma20": FactorSpec("price_to_ma20", "trend", 1, "Close / SMA(20)", lambda df: _close(df) / _close(df).rolling(20).mean()),
    "price_to_ma60": FactorSpec("price_to_ma60", "trend", 1, "Close / SMA(60)", lambda df: _close(df) / _close(df).rolling(60).mean()),
    "ma_ratio_20_60": FactorSpec(
        "ma_ratio_20_60", "trend", 1,
        "SMA(20) / SMA(60) - 1",
        lambda df: _close(df).rolling(20).mean() / _close(df).rolling(60).mean() - 1.0,
    ),
    "range_pct_20": FactorSpec(
        "range_pct_20", "volatility", -1,
        "Average (high - low) / close over 20 sessions",
        lambda df: ((df["High"].astype(float) - df["Low"].astype(float)) / _close(df)).rolling(20).mean(),
    ),
    "clv": FactorSpec(
        "clv", "momentum", 1,
        "Close location value: (close - low) / (high - low)",
        lambda df: (df["Close"].astype(float) - df["Low"].astype(float))
        / (df["High"].astype(float) - df["Low"].astype(float)).replace(0, float("nan")),
    ),
    "gap_pct": FactorSpec(
        "gap_pct", "momentum", 1,
        "Open versus the previous close",
        lambda df: df["Open"].astype(float) / _close(df).shift(1) - 1.0,
    ),
}


def get_factor(name: str) -> Callable[[pd.DataFrame], pd.Series]:
    return FACTORS[name].func
