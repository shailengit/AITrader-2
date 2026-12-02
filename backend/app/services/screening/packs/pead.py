"""Post-earnings drift, point-in-time safe.

Only reads an earnings period that ended on or before the run's `as_of`; a
future period is ignored even if its surprise is enormous.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from app.services.screening.packs.base import PackResult, finite


class PeadPack:
    slug = "pead"
    title = "Post-Earnings Drift"
    description = "Reported EPS surprise >= 5% with price holding above its 20-day average."

    def evaluate(
        self, ticker: str, bars: Optional[pd.DataFrame], context: dict
    ) -> Optional[PackResult]:
        earnings = context.get("earnings") or {}
        as_of = context.get("as_of")
        period_end = earnings.get("period_end")
        if not period_end or not as_of:
            return None
        if str(period_end) > str(as_of):
            return None

        surprise = earnings.get("surprise_pct")
        proxy = earnings.get("eps_growth_yoy")
        trigger = surprise if surprise is not None else proxy
        if not finite(trigger) or float(trigger) < 5.0:
            return None

        if bars is None or len(bars) < 20:
            return None
        close = bars["Close"].astype(float)
        last = float(close.iloc[-1])
        ma20 = float(close.tail(20).mean())
        if not finite(last, ma20) or last <= ma20:
            return None

        first_reason = (
            "reported EPS surprise"
            if surprise is not None
            else "EPS growth (no estimate source)"
        )
        return PackResult(
            ticker=ticker,
            score=round(min(100.0, float(trigger) * 2.0), 2),
            reasons=[first_reason, "price above MA20"],
            metrics={
                "surprise_pct": round(float(trigger), 2),
                "period_end": str(period_end),
                "estimate_source": 1.0 if surprise is not None else 0.0,
            },
        )
