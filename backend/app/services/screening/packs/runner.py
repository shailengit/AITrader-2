"""Run a screener pack across a capped universe and persist the outcome."""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, timedelta
from typing import Dict, List, Optional

import pandas as pd

from app.services.data_service import DataService
from app.services.markov import posture_service
from app.services.screening.packs import get_pack
from app.services.screening.packs.base import PackResult

logger = logging.getLogger(__name__)

PACK_LOOKBACK_DAYS = 420
RS_LOOKBACK_SESSIONS = 126


def _daily(ticker: str, as_of: str, lookback_days: int = PACK_LOOKBACK_DAYS):
    start = (date.fromisoformat(as_of) - timedelta(days=lookback_days)).isoformat()
    try:
        return DataService.get_ohlcv_data(ticker, start, as_of, frequency="daily")
    except Exception as exc:
        logger.warning("pack bars failed for %s: %s", ticker, exc)
        return None


def _relative_strength(bars: pd.DataFrame, benchmark: Optional[pd.DataFrame]) -> Optional[float]:
    if bars is None or benchmark is None:
        return None
    if len(bars) <= RS_LOOKBACK_SESSIONS or len(benchmark) <= RS_LOOKBACK_SESSIONS:
        return None
    stock = bars["Close"].astype(float)
    bench = benchmark["Close"].astype(float)
    stock_ret = float(stock.iloc[-1]) / float(stock.iloc[-1 - RS_LOOKBACK_SESSIONS]) - 1.0
    bench_ret = float(bench.iloc[-1]) / float(bench.iloc[-1 - RS_LOOKBACK_SESSIONS]) - 1.0
    return stock_ret - bench_ret


def _financials(ticker: str, as_of: str) -> dict:
    """EPS growth vs the same quarter a year ago, point-in-time by report_date."""
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        with SessionLocal() as session:
            rows = session.execute(
                text(
                    "SELECT report_date::text, diluted_eps FROM stock_financials_quarterly "
                    "WHERE ticker = :ticker AND report_date <= :as_of "
                    "AND diluted_eps IS NOT NULL "
                    "ORDER BY report_date DESC LIMIT 8"
                ),
                {"ticker": ticker.upper(), "as_of": as_of},
            ).all()
    except Exception as exc:
        logger.warning("financials read failed for %s: %s", ticker, exc)
        return {}

    if len(rows) < 5:
        return {}
    latest_date, latest_eps = rows[0]
    year_ago_eps = rows[4][1]
    try:
        latest = float(latest_eps)
        year_ago = float(year_ago_eps)
    except (TypeError, ValueError):
        return {}
    if latest <= 0 or year_ago <= 0:
        return {"period_end": latest_date}
    growth = (latest / year_ago - 1.0) * 100.0
    return {
        "period_end": latest_date,
        "eps_growth_yoy": growth,
        "eps_growth_qoq": growth,
    }


def _market_context() -> dict:
    snapshot = posture_service.latest_snapshot()
    if not snapshot:
        return {"distribution_status": "NORMAL", "source": "default"}
    return {
        "distribution_status": snapshot.get("distribution_status", "NORMAL"),
        "top_status": snapshot.get("top_status", "LOW"),
        "source": "posture",
    }


def run_pack(
    slug: str,
    *,
    as_of: Optional[str] = None,
    tickers: Optional[List[str]] = None,
    universe_limit: int = 200,
    max_workers: int = 8,
) -> dict:
    pack = get_pack(slug)
    if pack is None:
        raise ValueError(f"unknown pack: {slug}")

    as_of = as_of or date.today().isoformat()
    tickers = [t.upper() for t in (tickers or posture_service.universe(universe_limit))]
    if not tickers:
        return {"pack": slug, "as_of": as_of, "universe_size": 0, "n_hits": 0, "results": []}

    benchmark = _daily("spy", as_of)
    market = _market_context()

    def evaluate_one(ticker: str) -> Optional[PackResult]:
        bars = _daily(ticker, as_of)
        if bars is None or len(bars) < 60:
            return None
        context = {
            "as_of": as_of,
            "market": market,
            "relative_strength": _relative_strength(bars, benchmark),
            "earnings": _financials(ticker, as_of),
        }
        try:
            return pack.evaluate(ticker, bars, context)
        except Exception as exc:
            logger.warning("pack %s failed for %s: %s", slug, ticker, exc)
            return None

    workers = max(1, min(max_workers, len(tickers)))
    results: List[PackResult] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for outcome in pool.map(evaluate_one, tickers):
            if outcome is not None:
                results.append(outcome)

    results.sort(key=lambda item: item.score, reverse=True)
    payload = {
        "pack": slug,
        "as_of": as_of,
        "universe_size": len(tickers),
        "n_hits": len(results),
        "results": [asdict(item) for item in results],
    }
    payload["run_id"] = persist_run(slug, as_of, len(tickers), results)
    payload["stored"] = payload["run_id"] is not None
    return payload


def persist_run(
    slug: str, as_of: str, universe_size: int, results: List[PackResult]
) -> Optional[str]:
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        with SessionLocal() as session:
            run_id = session.execute(
                text(
                    "INSERT INTO screener_pack_run "
                    "(pack, as_of_date, universe_size, n_hits, config, results, status) "
                    "VALUES (:pack, :as_of, :universe_size, :n_hits, CAST(:config AS jsonb), "
                    "        CAST(:results AS jsonb), 'completed') RETURNING id::text"
                ),
                {
                    "pack": slug,
                    "as_of": as_of,
                    "universe_size": universe_size,
                    "n_hits": len(results),
                    "config": json.dumps({"pack": slug}),
                    "results": json.dumps([asdict(item) for item in results]),
                },
            ).scalar()
            session.commit()
            return run_id
    except Exception as exc:
        logger.warning("pack run persistence failed: %s", exc)
        return None
