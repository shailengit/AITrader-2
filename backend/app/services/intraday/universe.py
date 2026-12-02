"""Tradable US-equity universe for the intraday desk.

`stock_metadata` is a present-day snapshot with only name/sector/cap; price and
liquidity come from bars. Exchange and float are enrichments we do not have, so
they are not filters — pretending otherwise would silently shrink the universe.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List

# Whole-word matches only: "United" must not be excluded by "unit".
_JUNK_RE = re.compile(
    r"\b(warrants?|rights?|units?|notes?|preferred|depositary)\b", re.IGNORECASE
)


@dataclass(frozen=True)
class UniverseRow:
    ticker: str
    name: str
    sector: str
    price: float
    avg_volume: float
    dollar_volume: float


def build_universe(
    rows: Iterable[dict],
    *,
    min_price: float = 5.0,
    min_avg_volume: float = 1_000_000.0,
    max_tickers: int = 400,
) -> List[UniverseRow]:
    universe: List[UniverseRow] = []
    for row in rows:
        ticker = (row.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        name = row.get("name") or ""
        if _JUNK_RE.search(name):
            continue
        try:
            price = float(row.get("close") or 0.0)
            avg_volume = float(row.get("avg_volume") or 0.0)
        except (TypeError, ValueError):
            continue
        if price < min_price or avg_volume < min_avg_volume:
            continue
        universe.append(
            UniverseRow(
                ticker=ticker,
                name=name,
                sector=row.get("sector") or "Unknown",
                price=price,
                avg_volume=avg_volume,
                dollar_volume=price * avg_volume,
            )
        )
    universe.sort(key=lambda item: item.dollar_volume, reverse=True)
    return universe[:max_tickers]
