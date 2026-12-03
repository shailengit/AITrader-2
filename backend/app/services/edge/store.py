"""Persist residual-edge attribution into ``edge_residual``.

One row per factor per run, so a candidate's residual exposure can be read back
after the request that produced it. ``candidate_id`` is optional: the endpoint
can persist an ad-hoc regression (NULL candidate) as well as one attached to a
pipeline candidate.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)


def _number(value: Any) -> Optional[float]:
    """A finite float or None. NaN/inf are not measurements; store SQL NULL."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None

_INSERT = text(
    """
    INSERT INTO edge_residual (candidate_id, factor, beta, tstat, hac_lag, r2)
    VALUES (:candidate_id, :factor, :beta, :tstat, :hac_lag, :r2)
    """
)


def residual_rows(result: Dict[str, Any]) -> List[dict]:
    """One row per regressed factor; an error result stores nothing."""
    if not result or result.get("error"):
        return []
    betas = result.get("betas") or {}
    tstats = result.get("tstats") or {}
    r2 = result.get("r2")
    lag = result.get("maxlags")
    return [
        {
            "factor": factor,
            "beta": _number(beta),
            "tstat": _number(tstats.get(factor)),
            "hac_lag": lag,
            "r2": _number(r2),
        }
        for factor, beta in betas.items()
    ]


def persist_residual(
    result: Dict[str, Any],
    *,
    candidate_id: Optional[str] = None,
    engine: Optional[Engine] = None,
) -> Dict[str, Any]:
    rows = residual_rows(result)
    if not rows:
        return {"rows": 0}
    for row in rows:
        row["candidate_id"] = candidate_id
    try:
        if engine is None:
            from app.db.database import engine as default_engine

            engine = default_engine
        with engine.begin() as conn:
            conn.execute(_INSERT, rows)
    except Exception as exc:
        logger.warning("edge_residual persistence failed: %s", exc)
        return {"rows": 0, "error": str(exc)}
    return {"rows": len(rows)}
