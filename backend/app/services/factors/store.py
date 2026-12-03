"""Persist factor IC results into ``factor_ic``.

The bench itself is pure; this module owns the only write. Row-building is a
separate pure function so the stored shape is testable without a database, and a
failed write is reported in the response instead of discarding the research
result the caller just waited for.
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

DEFAULT_UNIVERSE = "sp1500"

_INSERT = text(
    """
    INSERT INTO factor_ic
        (factor, universe, start_date, end_date, horizon, ic_mean, ic_std, icir, n)
    VALUES
        (:factor, :universe, :start_date, :end_date, :horizon, :ic_mean, :ic_std, :icir, :n)
    """
)


def ic_rows(result: Dict[str, Any], universe: str = DEFAULT_UNIVERSE) -> List[dict]:
    """One row per factor with a non-empty IC series.

    ``n == 0`` means there were not enough cross-sections to compute anything;
    persisting it would be a misleading zero rather than a measurement.
    """
    rows: List[dict] = []
    factors = result.get("factors") or {}
    for name, summary in factors.items():
        if not isinstance(summary, dict) or int(summary.get("n") or 0) <= 0:
            continue
        rows.append({
            "factor": name,
            "universe": universe,
            "start_date": result.get("start"),
            "end_date": result.get("as_of"),
            "horizon": int(result.get("horizon") or 5),
            "ic_mean": _number(summary.get("ic_mean")),
            "ic_std": _number(summary.get("ic_std")),
            "icir": _number(summary.get("icir")),
            "n": int(summary.get("n") or 0),
        })
    return rows


def persist_ic(
    result: Dict[str, Any],
    *,
    universe: str = DEFAULT_UNIVERSE,
    engine: Optional[Engine] = None,
) -> Dict[str, Any]:
    """Insert one ``factor_ic`` row per factor; never raise into the endpoint."""
    rows = ic_rows(result, universe)
    if not rows:
        return {"rows": 0}
    try:
        if engine is None:
            from app.db.database import engine as default_engine

            engine = default_engine
        with engine.begin() as conn:
            conn.execute(_INSERT, rows)
    except Exception as exc:
        logger.warning("factor_ic persistence failed: %s", exc)
        return {"rows": 0, "error": str(exc)}
    return {"rows": len(rows)}
