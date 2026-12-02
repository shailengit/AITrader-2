"""Settle a decision against realized prices and a benchmark."""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Dict, Optional

logger = logging.getLogger(__name__)

SHORT_ACTIONS = {"SELL", "AVOID"}


def evaluate_outcome(
    *,
    entry: float,
    exit_price: float,
    bench_entry: float,
    bench_exit: float,
    decision_type: str,
) -> Dict[str, object]:
    if entry <= 0 or bench_entry <= 0:
        raise ValueError("entry prices must be positive")
    decision_return = exit_price / entry - 1.0
    benchmark_return = bench_exit / bench_entry - 1.0
    alpha = decision_return - benchmark_return
    short = str(decision_type).upper() in SHORT_ACTIONS
    hit = decision_return < 0 if short else decision_return > 0
    return {
        "decision_return": round(decision_return, 6),
        "benchmark_return": round(benchmark_return, 6),
        "alpha": round(alpha, 6),
        "hit": hit,
    }


def _close_on(ticker: str, on: str, session) -> Optional[float]:
    try:
        from sqlalchemy import text

        from app.utils.security import get_safe_table_name

        table = get_safe_table_name(ticker.upper())
        row = session.execute(
            text(
                f'SELECT "Close" FROM "{table}" WHERE "Date"::date <= :d '
                f'ORDER BY "Date" DESC LIMIT 1'
            ),
            {"d": on},
        ).first()
        return float(row[0]) if row and row[0] is not None else None
    except Exception as exc:
        logger.warning("price read failed for %s on %s: %s", ticker, on, exc)
        return None


def _trading_days_after(start: str, sessions: int) -> str:
    """Approximate settlement date; the price lookup uses the last close on/before it."""
    return (date.fromisoformat(start) + timedelta(days=int(sessions * 1.5) + 3)).isoformat()


def settle_decision(
    decision_id: str,
    *,
    sessions: int = 5,
    benchmark: str = "SPY",
    session=None,
) -> Optional[Dict[str, object]]:
    """Compute and store the outcome for a decision row. Returns the outcome or None."""
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        owns = session is None
        db = session or SessionLocal()
        try:
            row = db.execute(
                text(
                    "SELECT ticker, as_of_date::text, decision_type FROM decision_record "
                    "WHERE id::text = :id"
                ),
                {"id": decision_id},
            ).mappings().first()
            if row is None:
                return None

            as_of = row["as_of_date"]
            settle_on = _trading_days_after(as_of, sessions)
            entry = _close_on(row["ticker"], as_of, db)
            exit_price = _close_on(row["ticker"], settle_on, db)
            bench_entry = _close_on(benchmark, as_of, db)
            bench_exit = _close_on(benchmark, settle_on, db)
            if None in (entry, exit_price, bench_entry, bench_exit):
                logger.warning("settlement data missing for decision %s", decision_id)
                return None

            outcome = evaluate_outcome(
                entry=entry,
                exit_price=exit_price,
                bench_entry=bench_entry,
                bench_exit=bench_exit,
                decision_type=row["decision_type"],
            )

            db.execute(
                text(
                    "INSERT INTO decision_outcome "
                    "(decision_id, settle_date, sessions, benchmark, decision_return, "
                    " benchmark_return, alpha, hit) "
                    "VALUES (CAST(:decision_id AS uuid), :settle_date, :sessions, :benchmark, "
                    "        :decision_return, :benchmark_return, :alpha, :hit) "
                    "ON CONFLICT (decision_id) DO UPDATE SET "
                    "  settle_date = EXCLUDED.settle_date, decision_return = EXCLUDED.decision_return, "
                    "  benchmark_return = EXCLUDED.benchmark_return, alpha = EXCLUDED.alpha, "
                    "  hit = EXCLUDED.hit"
                ),
                {
                    "decision_id": decision_id,
                    "settle_date": settle_on,
                    "sessions": sessions,
                    "benchmark": benchmark.upper(),
                    "decision_return": outcome["decision_return"],
                    "benchmark_return": outcome["benchmark_return"],
                    "alpha": outcome["alpha"],
                    "hit": outcome["hit"],
                },
            )
            db.commit()
            return {**outcome, "settle_date": settle_on, "entry": entry, "exit": exit_price}
        finally:
            if owns:
                db.close()
    except Exception as exc:
        logger.warning("decision settlement failed: %s", exc)
        return None
