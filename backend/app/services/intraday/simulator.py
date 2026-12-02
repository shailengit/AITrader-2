"""Bootstrap replay (“Time Machine”) over historical intraday sessions.

Each session is normalised to its first open, then paths are assembled by picking
a past session and a nearby bar for every slot. The stop is checked before the
target inside each bar — the conservative assumption.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class SimulationResult:
    status: str
    n_paths: int
    n_sessions: int
    hit_rate: Optional[float]
    breakeven_hit_rate: float
    median_final: Optional[float]
    p05_final: Optional[float]
    p95_final: Optional[float]
    verdict: str


def _verdict(hit_rate: float, breakeven: float) -> str:
    edge = hit_rate - breakeven
    if edge >= 0.15:
        return "strongly"
    if edge >= 0.05:
        return "leans"
    return "coin_flip"


def simulate_paths(
    sessions: Iterable[pd.DataFrame],
    *,
    entry: float,
    stop: float,
    target: float,
    n_paths: int = 10_000,
    seed: int = 19,
    min_sessions: int = 20,
    jitter: int = 2,
) -> SimulationResult:
    if stop >= entry:
        raise ValueError("stop must be below entry")
    if target <= entry:
        raise ValueError("target must be above entry")

    usable = [frame for frame in sessions if frame is not None and len(frame) > 0]
    reward = (target - entry) / (entry - stop)
    breakeven = 1.0 / (1.0 + reward)

    if len(usable) < min_sessions:
        return SimulationResult(
            status="insufficient_data",
            n_paths=n_paths,
            n_sessions=len(usable),
            hit_rate=None,
            breakeven_hit_rate=breakeven,
            median_final=None,
            p05_final=None,
            p95_final=None,
            verdict="insufficient_data",
        )

    pool: List[np.ndarray] = []
    for frame in usable:
        base = float(frame["Open"].iloc[0])
        if base <= 0:
            continue
        pool.append(
            np.stack([
                frame["Open"].astype(float).to_numpy() / base,
                frame["High"].astype(float).to_numpy() / base,
                frame["Low"].astype(float).to_numpy() / base,
                frame["Close"].astype(float).to_numpy() / base,
            ], axis=1)
        )
    if len(pool) < min_sessions:
        return SimulationResult(
            status="insufficient_data",
            n_paths=n_paths,
            n_sessions=len(pool),
            hit_rate=None,
            breakeven_hit_rate=breakeven,
            median_final=None,
            p05_final=None,
            p95_final=None,
            verdict="insufficient_data",
        )

    rng = np.random.default_rng(seed)
    slots = min(len(bars) for bars in pool)
    finals: List[float] = []
    hits = 0

    for _ in range(n_paths):
        price = entry
        for slot in range(slots):
            bars = pool[int(rng.integers(len(pool)))]
            index = slot + int(rng.integers(-jitter, jitter + 1))
            index = min(max(index, 0), len(bars) - 1)
            _, high, low, close = bars[index] * entry

            if low <= stop:
                price = stop
                break
            if high >= target:
                price = target
                hits += 1
                break
            price = float(close)

        finals.append(price / entry - 1.0)

    returns = np.asarray(finals, dtype=float)
    hit_rate = hits / n_paths
    return SimulationResult(
        status="ok",
        n_paths=n_paths,
        n_sessions=len(pool),
        hit_rate=hit_rate,
        breakeven_hit_rate=breakeven,
        median_final=round(float(np.percentile(returns, 50)), 6),
        p05_final=round(float(np.percentile(returns, 5)), 6),
        p95_final=round(float(np.percentile(returns, 95)), 6),
        verdict=_verdict(hit_rate, breakeven),
    )
