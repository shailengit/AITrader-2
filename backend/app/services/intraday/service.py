"""Data access and orchestration for the intraday desk.

Thin by design: the rules live in the pure modules (`setups`, `entry`,
`exit_plan`, `risk_gate`, `simulator`); this layer only loads bars and wires them.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Sequence

import pandas as pd

from app.services import market_calendar as cal
from app.services.data_service import DataService
from app.services.intraday.entry import OrbState, detect_trigger
from app.services.intraday.exit_plan import ExitPlan, build_exit_plan
from app.services.intraday.indicators import average_true_range
from app.services.intraday.setups import SetupHit, scan_daily
from app.services.intraday.simulator import SimulationResult, simulate_paths

DEFAULT_LOOKBACK_DAYS = 90
DEFAULT_MIN_PRICE = 5.0
DEFAULT_MIN_AVG_VOLUME = 1_000_000.0


def default_universe(limit: int = 200) -> List[str]:
    """Liquid-by-cap starting list; price/volume floors are applied after loading."""
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT ticker FROM stock_metadata "
                    "WHERE ticker IS NOT NULL AND market_cap IS NOT NULL "
                    "ORDER BY market_cap DESC LIMIT :n"
                ),
                {"n": max(1, int(limit))},
            ).all()
        return [row[0] for row in rows if row[0]]
    except Exception:
        return []


def load_daily_bars(
    ticker: str, as_of: str, lookback_days: int = DEFAULT_LOOKBACK_DAYS
) -> Optional[pd.DataFrame]:
    start = (date.fromisoformat(as_of) - timedelta(days=lookback_days)).isoformat()
    return DataService.get_ohlcv_data(ticker, start, as_of, frequency="daily")


def session_query_range(session_date: str) -> tuple[str, str]:
    """`Date` in sp1500_1m is a timestamp; the upper bound must be exclusive."""
    start = date.fromisoformat(session_date)
    return start.isoformat(), (start + timedelta(days=1)).isoformat()


def _scan_one(
    ticker: str,
    as_of: str,
    lookback_days: int,
    min_price: float,
    min_avg_volume: float,
) -> List[SetupHit]:
    frame = load_daily_bars(ticker, as_of, lookback_days)
    if frame is None or len(frame) < 21:
        return []
    price = float(frame["Close"].iloc[-1])
    avg_volume = float(frame["Volume"].tail(20).mean())
    if price < min_price or avg_volume < min_avg_volume:
        return []
    return scan_daily(ticker, frame)


def scan_setups(
    tickers: Iterable[str],
    as_of: str,
    *,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    min_price: float = DEFAULT_MIN_PRICE,
    min_avg_volume: float = DEFAULT_MIN_AVG_VOLUME,
    max_workers: int = 8,
) -> List[SetupHit]:
    tickers = [ticker.strip().upper() for ticker in tickers if ticker and ticker.strip()]
    if not tickers:
        return []

    workers = max(1, min(max_workers, len(tickers)))
    hits: List[SetupHit] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(
                _scan_one, ticker, as_of, lookback_days, min_price, min_avg_volume
            )
            for ticker in tickers
        ]
        for future in futures:
            try:
                hits.extend(future.result())
            except Exception:
                continue
    hits.sort(key=lambda hit: hit.score, reverse=True)
    return hits


def build_session_plan(
    ticker: str,
    session_date: str,
    *,
    interval: str = "5m",
    stop_mode: str = "or_mid",
    atr_mult: float = 1.5,
    r_targets: Sequence[float] = (1.0, 2.0),
) -> Dict[str, object]:
    start, end = session_query_range(session_date)
    frame = DataService.get_candles(ticker, start, end, interval)
    flat_by = cal.flat_by_time(date.fromisoformat(session_date)).strftime("%H:%M")

    if frame is None or frame.empty:
        return {
            "ticker": ticker.upper(),
            "session_date": session_date,
            "triggered": False,
            "reason": "no_data",
            "flat_by": flat_by,
            "state": None,
            "plan": None,
        }

    state: OrbState = detect_trigger(frame)
    result: Dict[str, object] = {
        "ticker": ticker.upper(),
        "session_date": session_date,
        "triggered": state.triggered,
        "reason": None if state.triggered else "no_trigger",
        "flat_by": flat_by,
        "state": asdict(state),
        "plan": None,
    }
    if not state.triggered:
        return result

    atr = average_true_range(frame) or max(state.or_high - state.or_low, 0.0001)
    plan: ExitPlan = build_exit_plan(
        entry=float(state.trigger_price),
        or_high=state.or_high,
        or_low=state.or_low,
        atr=atr,
        stop_mode=stop_mode,
        atr_mult=atr_mult,
        r_targets=r_targets,
        flat_by=flat_by,
    )
    result["plan"] = asdict(plan)
    result["atr"] = round(atr, 4)
    return result


def time_machine(
    ticker: str,
    *,
    entry: float,
    stop: float,
    target: float,
    end_date: Optional[str] = None,
    sessions: int = 40,
    n_paths: int = 5_000,
    seed: int = 19,
) -> SimulationResult:
    end = date.fromisoformat(end_date) if end_date else date.today()
    start = end - timedelta(days=max(sessions * 2, 60))
    frame = DataService.get_candles(
        ticker, start.isoformat(), (end + timedelta(days=1)).isoformat(), "5m"
    )
    if frame is None or frame.empty:
        return simulate_paths([], entry=entry, stop=stop, target=target, n_paths=n_paths)

    by_session = [group for _, group in frame.groupby(frame.index.date)]
    by_session = by_session[-sessions:]
    return simulate_paths(
        by_session, entry=entry, stop=stop, target=target, n_paths=n_paths, seed=seed
    )
