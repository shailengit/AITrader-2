"""IC bench: load a capped universe once, then score every factor against forward returns."""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional

import pandas as pd

from app.services.data_service import DataService
from app.services.factors.definitions import FACTORS, get_factor
from app.services.factors.panel import forward_returns, ic_series, ic_summary

logger = logging.getLogger(__name__)

PANEL_LOOKBACK_DAYS = 500
MIN_BARS = 80
MAX_WORKERS = 8

# Same supported-symbol rule as the posture fanout: dashes are rejected by the
# data layer, so they are filtered before any query is issued.
_SUPPORTED_TICKER = re.compile(r"^[A-Z]{1,5}$")


def _clean_tickers(tickers: Iterable[str]) -> List[str]:
    cleaned: List[str] = []
    seen = set()
    for ticker in tickers:
        symbol = (ticker or "").strip().upper()
        if not _SUPPORTED_TICKER.match(symbol) or symbol in seen:
            continue
        seen.add(symbol)
        cleaned.append(symbol)
    return cleaned


def ic_from_frames(
    frames: Dict[str, pd.DataFrame],
    factor_names: Optional[Iterable[str]] = None,
    *,
    horizon: int = 5,
) -> Dict[str, dict]:
    usable = {
        ticker: frame
        for ticker, frame in frames.items()
        if frame is not None and len(frame) >= MIN_BARS
    }
    if len(usable) < 3:
        return {}

    closes = pd.DataFrame({ticker: frame["Close"].astype(float) for ticker, frame in usable.items()})
    closes = closes.sort_index()
    forward = forward_returns(closes, horizon)

    names = list(factor_names or FACTORS.keys())
    results: Dict[str, dict] = {}
    for name in names:
        factor = get_factor(name)
        panel = pd.DataFrame(
            {ticker: factor(frame) for ticker, frame in usable.items()}
        ).sort_index()
        summary = ic_summary(ic_series(panel, forward))
        summary["direction"] = FACTORS[name].direction
        summary["family"] = FACTORS[name].family
        results[name] = summary
    return results


def _daily(ticker: str, as_of: str) -> Optional[pd.DataFrame]:
    start = (date.fromisoformat(as_of) - timedelta(days=PANEL_LOOKBACK_DAYS)).isoformat()
    try:
        return DataService.get_ohlcv_data(ticker, start, as_of, frequency="daily")
    except Exception as exc:
        logger.warning("factor panel bars failed for %s: %s", ticker, exc)
        return None


def run_ic(
    tickers: Optional[List[str]] = None,
    *,
    as_of: Optional[str] = None,
    factor_names: Optional[List[str]] = None,
    horizon: int = 5,
    universe_limit: int = 100,
    max_workers: int = 8,
) -> dict:
    as_of = as_of or date.today().isoformat()
    start = (date.fromisoformat(as_of) - timedelta(days=PANEL_LOOKBACK_DAYS)).isoformat()
    if not tickers:
        from app.services.markov.posture_service import universe

        tickers = universe(universe_limit)
    # Clamp and validate regardless of where the list came from: a caller can
    # otherwise fan out to an unbounded number of DB reads.
    limit = max(1, int(universe_limit))
    tickers = _clean_tickers(tickers)[:limit]
    if not tickers:
        return {"as_of": as_of, "start": start, "horizon": horizon,
                "universe_size": 0, "factors": {}}

    workers = max(1, min(int(max_workers), MAX_WORKERS, len(tickers)))
    frames: Dict[str, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for ticker, frame in zip(tickers, pool.map(lambda t: _daily(t, as_of), tickers)):
            if frame is not None:
                frames[ticker] = frame

    return {
        "as_of": as_of,
        "start": start,
        "horizon": horizon,
        "universe_size": len(frames),
        "factors": ic_from_frames(frames, factor_names, horizon=horizon),
    }
