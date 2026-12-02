"""Screener pack contract shared by every preset."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol

import pandas as pd


def finite(*values) -> bool:
    """True only if every value is a real number. NaN comparisons are always
    false, so a missing bar would otherwise sail through `<`/`>` checks."""
    for value in values:
        if value is None:
            return False
        try:
            if not math.isfinite(float(value)):
                return False
        except (TypeError, ValueError):
            return False
    return True


@dataclass(frozen=True)
class PackResult:
    ticker: str
    score: float
    reasons: List[str] = field(default_factory=list)
    metrics: Dict[str, float] = field(default_factory=dict)


class ScreenPack(Protocol):
    slug: str
    title: str
    description: str

    def evaluate(
        self, ticker: str, bars: Optional[pd.DataFrame], context: dict
    ) -> Optional[PackResult]:
        ...
