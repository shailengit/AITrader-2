"""Forecast result contract shared by every provider."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Protocol

import pandas as pd


@dataclass(frozen=True)
class ForecastResult:
    ticker: str
    as_of: str
    horizon: int
    model: str
    last_close: float
    paths: List[List[float]]
    point: List[float]
    p05: List[float]
    p50: List[float]
    p95: List[float]
    direction_prob: float
    device: str = ""
    latency_ms: int = 0
    meta: Dict[str, object] = field(default_factory=dict)


class ForecastProvider(Protocol):
    name: str

    def forecast(
        self,
        ticker: str,
        bars: pd.DataFrame,
        *,
        horizon: int,
        sample_count: int,
        seed: int,
    ) -> ForecastResult:
        ...
