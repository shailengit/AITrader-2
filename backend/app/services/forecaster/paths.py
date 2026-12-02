"""Aggregate sampled price paths into a fan chart and a direction probability."""
from __future__ import annotations

from typing import List, Sequence

import numpy as np

from app.services.forecaster.base import ForecastResult


def summarize_paths(
    paths: Sequence[Sequence[float]],
    *,
    last_close: float,
    ticker: str,
    as_of: str,
    model: str,
    horizon: int,
    device: str = "",
    latency_ms: int = 0,
    meta: dict = None,
) -> ForecastResult:
    if not paths:
        raise ValueError("at least one path is required")
    for path in paths:
        if len(path) != horizon:
            raise ValueError(f"every path must have length {horizon}")

    matrix = np.asarray(paths, dtype=float)
    if not np.isfinite(matrix).all():
        raise ValueError("paths contain non-finite values")

    point = matrix.mean(axis=0)
    p05 = np.percentile(matrix, 5, axis=0)
    p50 = np.percentile(matrix, 50, axis=0)
    p95 = np.percentile(matrix, 95, axis=0)
    finals = matrix[:, -1]
    direction_prob = float(np.mean(finals > last_close)) if last_close > 0 else 0.0

    return ForecastResult(
        ticker=ticker,
        as_of=as_of,
        horizon=horizon,
        model=model,
        last_close=float(last_close),
        paths=[[float(value) for value in path] for path in paths],
        point=[float(value) for value in point],
        p05=[float(value) for value in p05],
        p50=[float(value) for value in p50],
        p95=[float(value) for value in p95],
        direction_prob=direction_prob,
        device=device,
        latency_ms=latency_ms,
        meta=meta or {},
    )
