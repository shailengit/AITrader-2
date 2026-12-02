"""CANSLIM, partial: C (EPS acceleration), N (new-high proximity), L (relative
strength), M (market direction).

The I component needs institutional holdings data this platform does not ingest,
so it is deliberately not scored. A pack that silently guessed I would be worse
than one that documents its scope.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from app.services.screening.packs.base import PackResult, finite


class CanslimPack:
    slug = "canslim"
    title = "CANSLIM (C·N·L·M)"
    description = "EPS acceleration, 52-week high proximity, relative strength, market confirmed."

    def evaluate(
        self, ticker: str, bars: Optional[pd.DataFrame], context: dict
    ) -> Optional[PackResult]:
        if bars is None or len(bars) < 200:
            return None

        close = bars["Close"].astype(float)
        last = float(close.iloc[-1])
        high_52w = float(close.tail(250).max())
        if not finite(last, high_52w) or high_52w <= 0:
            return None
        near_high = last >= 0.85 * high_52w

        relative_strength = context.get("relative_strength")
        rs_ok = finite(relative_strength) and float(relative_strength) >= 0.0

        market = context.get("market") or {}
        market_ok = market.get("distribution_status", "NORMAL") not in ("HIGH", "SEVERE")

        if not (near_high and rs_ok and market_ok):
            return None

        eps_growth = context.get("eps_growth_yoy", context.get("eps_growth_qoq"))
        c_ok = eps_growth is not None and float(eps_growth) >= 25.0

        score = 40.0
        reasons = ["new-high proximity", "relative strength", "market confirmed"]
        if c_ok:
            score += 30.0
            reasons.insert(0, "EPS acceleration")
        if float(relative_strength) >= 0.05:
            score += 30.0

        return PackResult(
            ticker=ticker,
            score=round(min(100.0, score), 2),
            reasons=reasons,
            metrics={
                "eps_growth_qoq": round(float(eps_growth), 2) if finite(eps_growth) else 0.0,
                "relative_strength": round(float(relative_strength), 4),
                "pct_of_52w_high": round(last / high_52w, 4) if high_52w else 0.0,
            },
        )
