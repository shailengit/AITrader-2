"""Naive drift/GBM baseline — always available, no weights.

It exists so the Forecast surface is useful before (and without) Kronos, and so a
Kronos run has something to be compared against.
"""
from __future__ import annotations

import time
from typing import List

import numpy as np
import pandas as pd

from app.services.forecaster.base import ForecastResult
from app.services.forecaster.paths import summarize_paths

MIN_BARS = 30
DRIFT_WINDOW = 60


class NaiveDriftProvider:
    name = "naive_drift"

    def forecast(
        self,
        ticker: str,
        bars: pd.DataFrame,
        *,
        horizon: int = 20,
        sample_count: int = 200,
        seed: int = 19,
    ) -> ForecastResult:
        if bars is None or len(bars) < MIN_BARS:
            raise ValueError(f"naive forecast needs at least {MIN_BARS} bars")
        if horizon < 1:
            raise ValueError("horizon must be positive")

        started = time.perf_counter()
        closes = bars["Close"].astype(float).to_numpy()
        last_close = float(closes[-1])
        window = closes[-(DRIFT_WINDOW + 1):]
        log_returns = np.diff(np.log(window))
        mu = float(np.mean(log_returns))
        sigma = float(np.std(log_returns))
        if not np.isfinite(mu) or not np.isfinite(sigma) or sigma <= 0:
            sigma = max(sigma if np.isfinite(sigma) else 0.0, 1e-6)

        rng = np.random.default_rng(seed)
        shocks = rng.standard_normal((sample_count, horizon))
        increments = np.exp(mu + sigma * shocks)
        paths: List[List[float]] = []
        for row in increments:
            series = last_close * np.cumprod(row)
            paths.append([float(value) for value in series])

        return summarize_paths(
            paths,
            last_close=last_close,
            ticker=ticker.upper(),
            as_of=str(bars.index[-1])[:10] if not isinstance(bars.index[-1], str) else bars.index[-1],
            model=self.name,
            horizon=horizon,
            latency_ms=int((time.perf_counter() - started) * 1000),
            meta={"mu": mu, "sigma": sigma, "sample_count": sample_count, "seed": seed},
        )
