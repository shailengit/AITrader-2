"""Deterministic 8-criterion reviewer for a strategy draft.

The reviewer exists to stop half-specified ideas from reaching the Strategy Lab.
Safety-critical criteria (lookahead, entry/exit, risk) can only produce REJECT;
softer gaps produce REVISE with the weighted score.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class Criterion:
    label: str
    weight: float


CRITERIA: Dict[str, Criterion] = {
    "hypothesis": Criterion("Falsifiable hypothesis", 1.0),
    "lookahead": Criterion("No lookahead", 1.5),
    "data": Criterion("Point-in-time data", 1.0),
    "entry_exit": Criterion("Entry and exit fully specified", 1.5),
    "risk": Criterion("Position sizing and stop", 1.5),
    "costs": Criterion("Costs and slippage", 1.0),
    "capacity": Criterion("Liquidity / capacity", 0.75),
    "oos": Criterion("Out-of-sample plan", 1.5),
}

CRITICAL = {"lookahead", "entry_exit", "risk"}
PASS_THRESHOLD = 60.0


def _non_empty(value) -> bool:
    return bool(str(value or "").strip())


def _passes(key: str, draft: Dict) -> bool:
    if key == "hypothesis":
        return _non_empty(draft.get("hypothesis"))
    if key == "lookahead":
        return draft.get("lookahead_safe") is True
    if key == "data":
        return draft.get("data_ready") is True
    if key == "entry_exit":
        return _non_empty(draft.get("entry_rule")) and _non_empty(draft.get("exit_rule"))
    if key == "risk":
        return draft.get("stop_loss") is not None and _non_empty(draft.get("sizing"))
    if key == "costs":
        cost = draft.get("cost_bps")
        try:
            return cost is not None and float(cost) >= 0
        except (TypeError, ValueError):
            return False
    if key == "capacity":
        return _non_empty(draft.get("capacity_note"))
    if key == "oos":
        return _non_empty(draft.get("oos_plan"))
    return False


def review(draft: Dict) -> Dict:
    checks = {}
    failed: List[str] = []
    earned = 0.0
    total = sum(spec.weight for spec in CRITERIA.values())

    for key, spec in CRITERIA.items():
        passed = _passes(key, draft)
        checks[key] = {"label": spec.label, "weight": spec.weight, "passed": passed}
        if passed:
            earned += spec.weight
        else:
            failed.append(key)

    score = round(100.0 * earned / total, 2)
    if any(key in CRITICAL for key in failed):
        verdict = "REJECT"
    elif not failed:
        verdict = "PASS"
    elif score >= PASS_THRESHOLD:
        verdict = "REVISE"
    else:
        verdict = "REJECT"

    return {
        "verdict": verdict,
        "score": score,
        "checks": checks,
        "failed": failed,
    }
