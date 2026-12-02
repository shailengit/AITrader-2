"""Exit plan for a day trade: stop, R-multiple targets, mandatory flat-by."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence

MIN_RISK_PCT = 0.0005  # 0.05% of price, matching the day-trader rule


@dataclass(frozen=True)
class ExitPlan:
    stop_mode: str
    stop_price: float
    targets: List[float]
    risk_per_share: float
    flat_by: str


def build_exit_plan(
    *,
    entry: float,
    or_high: float,
    or_low: float,
    atr: float,
    stop_mode: str = "or_mid",
    atr_mult: float = 1.5,
    pct_stop: float = 0.02,
    r_targets: Sequence[float] = (1.0, 2.0),
    flat_by: str = "15:55",
    min_risk_pct: float = MIN_RISK_PCT,
) -> ExitPlan:
    if entry <= 0:
        raise ValueError("entry must be positive")

    stops = {
        "or_mid": (or_high + or_low) / 2.0,
        "or_low": or_low,
        "atr": entry - atr_mult * atr,
        "pct": entry * (1.0 - pct_stop),
    }
    if stop_mode not in stops:
        raise ValueError(f"unknown stop_mode: {stop_mode}")
    stop_price = round(float(stops[stop_mode]), 4)

    if stop_price >= entry:
        raise ValueError("stop must be below entry")
    risk = entry - stop_price
    if risk / entry < min_risk_pct:
        raise ValueError(f"risk per share is below the {min_risk_pct:.4%} floor")
    if any(target <= 0 for target in r_targets):
        raise ValueError("targets must be positive R multiples")

    return ExitPlan(
        stop_mode=stop_mode,
        stop_price=stop_price,
        targets=[round(entry + multiple * risk, 4) for multiple in r_targets],
        risk_per_share=round(risk, 4),
        flat_by=flat_by,
    )
