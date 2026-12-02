"""Persist intraday scans. Failure-isolated: the scan still returns if the DB is down."""
from __future__ import annotations

import json
import logging
from typing import Iterable, Optional

from app.services.intraday.setups import SetupHit

logger = logging.getLogger(__name__)


def persist_scan(
    as_of: str,
    hits: Iterable[SetupHit],
    *,
    universe_size: int,
    config: dict,
) -> Optional[str]:
    hits = list(hits)
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        with SessionLocal() as session:
            scan_id = session.execute(
                text(
                    "INSERT INTO intraday_scan_run "
                    "(as_of_date, universe_size, n_candidates, config, status, completed_at) "
                    "VALUES (:as_of, :universe_size, :n_candidates, CAST(:config AS jsonb), "
                    "        'completed', now()) RETURNING id::text"
                ),
                {
                    "as_of": as_of,
                    "universe_size": universe_size,
                    "n_candidates": len(hits),
                    "config": json.dumps(config),
                },
            ).scalar()

            for hit in hits:
                session.execute(
                    text(
                        "INSERT INTO intraday_setup "
                        "(scan_run_id, as_of_date, ticker, setup, side, score, "
                        " trigger_price, entry_window_start, entry_window_end, metadata) "
                        "VALUES (:scan_id, :as_of, :ticker, :setup, 'long', :score, "
                        "        :trigger_price, '09:45', '15:30', CAST(:metadata AS jsonb))"
                    ),
                    {
                        "scan_id": scan_id,
                        "as_of": as_of,
                        "ticker": hit.ticker,
                        "setup": hit.setup,
                        "score": hit.score,
                        "trigger_price": hit.trigger_price,
                        "metadata": json.dumps(hit.metadata),
                    },
                )
            session.commit()
            return scan_id
    except Exception as exc:
        logger.warning("intraday scan persistence failed: %s", exc)
        return None
