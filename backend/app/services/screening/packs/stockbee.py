"""Stockbee momentum burst: a 4%+ move on volume expansion."""
from __future__ import annotations

from typing import Optional

import pandas as pd

from app.services.screening.packs.base import PackResult, finite


class StockbeeBurstPack:
    slug = "stockbee"
    title = "Stockbee Momentum Burst"
    description = "A 4%+ day on at least 1.5x its 20-day average volume."

    def evaluate(
        self, ticker: str, bars: Optional[pd.DataFrame], context: dict
    ) -> Optional[PackResult]:
        if bars is None or len(bars) < 25:
            return None

        close = bars["Close"].astype(float)
        volume = bars["Volume"].astype(float)
        high = bars["High"].astype(float)
        low = bars["Low"].astype(float)

        last = float(close.iloc[-1])
        prev = float(close.iloc[-2])
        avg_volume = float(volume.tail(20).mean())
        if not finite(last, prev, avg_volume) or prev <= 0 or avg_volume <= 0:
            return None

        gain = last / prev - 1.0
        if gain < 0.04 or float(volume.iloc[-1]) < 1.5 * avg_volume:
            return None

        bar_range = float(high.iloc[-1]) - float(low.iloc[-1])
        avg_range = float((high - low).tail(20).mean())
        expansion = avg_range > 0 and bar_range > 1.2 * avg_range

        reasons = ["4%+ move", "volume expansion"]
        if expansion:
            reasons.append("range expansion")
        return PackResult(
            ticker=ticker,
            score=round(gain * 100.0, 2),
            reasons=reasons,
            metrics={
                "gain": round(gain, 5),
                "volume_ratio": round(float(volume.iloc[-1]) / avg_volume, 3),
            },
        )
