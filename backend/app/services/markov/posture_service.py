"""Build and persist the daily market-posture snapshot.

The rules live in `market_posture.py`; this module only loads a capped panel from
`sp1500_1d`, feeds the rules, and caches one row per date.
"""
from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional

import pandas as pd

from app.services.data_service import DataService
from app.services.markov.market_posture import (
    breadth_scores,
    distribution_days,
    distribution_status,
    follow_through_day,
    top_risk,
    top_status,
    uptrend_ratio,
)

logger = logging.getLogger(__name__)

DEFAULT_UNIVERSE_LIMIT = 500
PANEL_LOOKBACK_DAYS = 420
INDEX_LOOKBACK_DAYS = 120

# `sanitize_ticker` rejects hyphens and the data layer only has plain tables, so
# multi-class symbols (BRK-B, BF.B) are skipped rather than crashing a fanout.
_SUPPORTED_TICKER = re.compile(r"^[A-Z]{1,5}$")


def filter_supported(tickers: List[str]) -> List[str]:
    seen = set()
    supported = []
    for ticker in tickers:
        symbol = (ticker or "").strip().upper()
        if not _SUPPORTED_TICKER.match(symbol) or symbol in seen:
            continue
        seen.add(symbol)
        supported.append(symbol)
    return supported


@dataclass(frozen=True)
class PostureSnapshot:
    as_of: str
    breadth_score: float
    pct_above_ma20: float
    pct_above_ma50: float
    pct_above_ma200: float
    uptrend_ratio: float
    ftd_date: Optional[str]
    ftd_status: str
    distribution_count: int
    distribution_status: str
    top_risk: float
    top_status: str
    universe_size: int
    ratios: Dict[str, Optional[float]] = field(default_factory=dict)


def universe(limit: int = DEFAULT_UNIVERSE_LIMIT) -> List[str]:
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
        return filter_supported([row[0] for row in rows if row[0]])
    except Exception as exc:
        logger.warning("posture universe query failed: %s", exc)
        return []


def _daily_bars(ticker: str, as_of: str, lookback_days: int) -> Optional[pd.DataFrame]:
    start = (date.fromisoformat(as_of) - timedelta(days=lookback_days)).isoformat()
    return DataService.get_ohlcv_data(ticker, start, as_of, frequency="daily")


def load_panel(as_of: str, tickers: List[str], max_workers: int = 8) -> Dict[str, pd.Series]:
    panel: Dict[str, pd.Series] = {}

    def load(ticker: str) -> None:
        try:
            frame = _daily_bars(ticker, as_of, PANEL_LOOKBACK_DAYS)
        except Exception as exc:
            logger.warning("posture bars failed for %s: %s", ticker, exc)
            return
        if frame is not None and len(frame) >= 50:
            panel[ticker] = frame["Close"].astype(float)

    workers = max(1, min(max_workers, len(tickers) or 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(load, tickers))
    return panel


def compute_snapshot(
    as_of: Optional[str] = None,
    *,
    universe_limit: int = DEFAULT_UNIVERSE_LIMIT,
    index_ticker: str = "spy",
) -> PostureSnapshot:
    as_of = as_of or date.today().isoformat()
    tickers = universe(universe_limit)
    panel = load_panel(as_of, tickers)

    pct20, pct50, pct200, score = breadth_scores(panel)
    uptrend = uptrend_ratio(panel)

    index = _daily_bars(index_ticker, as_of, INDEX_LOOKBACK_DAYS)
    dist_count = distribution_days(index)
    ftd_date, ftd_status = follow_through_day(index)

    below_ma50 = False
    if index is not None and len(index) >= 50:
        close = float(index["Close"].iloc[-1])
        below_ma50 = close < float(index["Close"].tail(50).mean())

    risk = top_risk(dist_count, score, below_ma50)
    if hasattr(ftd_date, "strftime"):
        ftd_label: Optional[str] = ftd_date.strftime("%Y-%m-%d")
    else:
        ftd_label = str(ftd_date) if ftd_date is not None else None

    return PostureSnapshot(
        as_of=as_of,
        breadth_score=score,
        pct_above_ma20=pct20,
        pct_above_ma50=pct50,
        pct_above_ma200=pct200,
        uptrend_ratio=uptrend,
        ftd_date=ftd_label,
        ftd_status=ftd_status,
        distribution_count=dist_count,
        distribution_status=distribution_status(dist_count),
        top_risk=risk,
        top_status=top_status(risk),
        universe_size=len(panel),
        ratios={},
    )


def persist_snapshot(snapshot: PostureSnapshot) -> bool:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO market_posture_daily "
                    "(date, breadth_score, pct_above_ma20, pct_above_ma50, pct_above_ma200, "
                    " uptrend_ratio, ftd_date, ftd_status, distribution_count, top_signal, updated_at) "
                    "VALUES (:date, :breadth, :ma20, :ma50, :ma200, :uptrend, :ftd_date, :ftd_status, "
                    "        :distribution, CAST(:top_signal AS jsonb), now()) "
                    "ON CONFLICT (date) DO UPDATE SET "
                    "  breadth_score = EXCLUDED.breadth_score, "
                    "  pct_above_ma20 = EXCLUDED.pct_above_ma20, "
                    "  pct_above_ma50 = EXCLUDED.pct_above_ma50, "
                    "  pct_above_ma200 = EXCLUDED.pct_above_ma200, "
                    "  uptrend_ratio = EXCLUDED.uptrend_ratio, "
                    "  ftd_date = EXCLUDED.ftd_date, "
                    "  ftd_status = EXCLUDED.ftd_status, "
                    "  distribution_count = EXCLUDED.distribution_count, "
                    "  top_signal = EXCLUDED.top_signal, "
                    "  updated_at = now()"
                ),
                {
                    "date": snapshot.as_of,
                    "breadth": snapshot.breadth_score,
                    "ma20": snapshot.pct_above_ma20,
                    "ma50": snapshot.pct_above_ma50,
                    "ma200": snapshot.pct_above_ma200,
                    "uptrend": snapshot.uptrend_ratio,
                    "ftd_date": snapshot.ftd_date,
                    "ftd_status": snapshot.ftd_status,
                    "distribution": snapshot.distribution_count,
                    "top_signal": _json(snapshot),
                },
            )
        return True
    except Exception as exc:
        logger.warning("posture persistence failed: %s", exc)
        return False


def _json(snapshot: PostureSnapshot) -> str:
    import json

    return json.dumps(asdict(snapshot))


def normalize_row(row: dict) -> dict:
    """Make a stored row look like a fresh snapshot for API consumers."""
    signal = row.get("top_signal") or {}
    if isinstance(signal, str):
        try:
            signal = json.loads(signal)
        except ValueError:
            signal = {}
    signal = signal or {}
    return {
        "as_of": row.get("date"),
        "breadth_score": row.get("breadth_score", 0.0),
        "pct_above_ma20": row.get("pct_above_ma20", 0.0),
        "pct_above_ma50": row.get("pct_above_ma50", 0.0),
        "pct_above_ma200": row.get("pct_above_ma200", 0.0),
        "uptrend_ratio": row.get("uptrend_ratio", 0.0),
        "ftd_date": row.get("ftd_date"),
        "ftd_status": row.get("ftd_status", "none"),
        "distribution_count": row.get("distribution_count", 0),
        "distribution_status": signal.get("distribution_status", "NORMAL"),
        "top_risk": signal.get("top_risk", 0.0),
        "top_status": signal.get("top_status", "LOW"),
        "universe_size": signal.get("universe_size", 0),
        "ratios": signal.get("ratios", {}),
    }


def latest_snapshot() -> Optional[dict]:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT date::text, breadth_score, pct_above_ma20, pct_above_ma50, "
                    "pct_above_ma200, uptrend_ratio, ftd_date::text, ftd_status, "
                    "distribution_count, top_signal, updated_at "
                    "FROM market_posture_daily ORDER BY date DESC LIMIT 1"
                )
            ).mappings().first()
        return normalize_row(dict(row)) if row else None
    except Exception as exc:
        logger.warning("posture read failed: %s", exc)
        return None


def history(days: int = 90) -> List[dict]:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT date::text, breadth_score, uptrend_ratio, distribution_count, "
                    "top_signal FROM market_posture_daily ORDER BY date DESC LIMIT :n"
                ),
                {"n": max(1, min(days, 1000))},
            ).mappings().all()
        return [dict(row) for row in rows]
    except Exception as exc:
        logger.warning("posture history read failed: %s", exc)
        return []
