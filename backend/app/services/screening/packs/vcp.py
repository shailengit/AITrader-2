"""Minervini-style VCP: trend intact, volatility contraction, volume dry-up."""
from __future__ import annotations

from typing import Optional

import pandas as pd

from app.services.screening.packs.base import PackResult, finite


class VcpPack:
    slug = "vcp"
    title = "Minervini VCP"
    description = "Uptrend with a tight 15-bar range and volume drying up before a breakout."

    def evaluate(
        self, ticker: str, bars: Optional[pd.DataFrame], context: dict
    ) -> Optional[PackResult]:
        if bars is None or len(bars) < 60:
            return None

        close = bars["Close"].astype(float)
        volume = bars["Volume"].astype(float)
        high = bars["High"].astype(float)
        low = bars["Low"].astype(float)

        last = float(close.iloc[-1])
        ma50 = float(close.tail(50).mean())
        ma200 = float(close.tail(200).mean()) if len(close) >= 200 else float(close.mean())
        if not finite(last, ma50, ma200) or not (last > ma50 > ma200):
            return None

        prev_close = close.shift(1)
        true_range = pd.concat(
            [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
        ).max(axis=1)
        atr_pct = float(true_range.tail(20).mean()) / last
        if not finite(atr_pct) or atr_pct > 0.05:
            return None

        window = close.tail(15)
        spread = (float(window.max()) - float(window.min())) / float(window.mean())
        if not finite(spread) or spread > 0.10:
            return None

        dry_ratio = float(volume.tail(5).mean()) / float(volume.tail(50).mean())
        if not finite(dry_ratio) or dry_ratio >= 0.80:
            return None

        score = round(min(100.0, (1 - atr_pct / 0.05) * 70 + (1 - spread / 0.10) * 30), 2)
        return PackResult(
            ticker=ticker,
            score=score,
            reasons=["trend intact", "tight range", "volume dry-up"],
            metrics={
                "atr_pct": round(atr_pct, 5),
                "spread": round(spread, 5),
                "dry_ratio": round(dry_ratio, 4),
            },
        )
