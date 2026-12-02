"""Alert specs for a day-trade session plan."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class AlertSpec:
    ticker: str
    kind: str  # above | below | time
    level: Optional[float] = None
    at_time: Optional[str] = None
    message: str = ""


def plan_alerts(plan: Dict[str, object]) -> List[AlertSpec]:
    ticker = str(plan.get("ticker") or "")
    state = plan.get("state") or {}
    if not ticker or not state:
        return []

    or_high = state.get("or_high")
    if or_high is None:
        return []

    specs: List[AlertSpec] = []
    seen_above = set()

    def add_above(level: float, label: str) -> None:
        if level is None or level in seen_above:
            return
        seen_above.add(level)
        specs.append(
            AlertSpec(ticker=ticker, kind="above", level=float(level),
                      message=f"{ticker} {label} {float(level):.2f}")
        )

    if not plan.get("triggered"):
        add_above(float(or_high), "opening-range high")
        return specs

    exit_plan = plan.get("plan") or {}
    trigger = state.get("trigger_price")
    if trigger is not None:
        add_above(float(trigger), "entry trigger")
    for target in exit_plan.get("targets") or []:
        add_above(float(target), "target")

    stop = exit_plan.get("stop_price")
    if stop is not None:
        specs.append(
            AlertSpec(ticker=ticker, kind="below", level=float(stop),
                      message=f"{ticker} stop {float(stop):.2f}")
        )

    flat_by = plan.get("flat_by")
    if flat_by:
        specs.append(
            AlertSpec(ticker=ticker, kind="time", at_time=str(flat_by),
                      message=f"{ticker} flat by {flat_by}")
        )
    return specs
