"""Residual-edge attribution: is the return explained by known factors?

OLS with HAC (Newey–West) standard errors, so overlapping horizons do not
produce overstated t-statistics.
"""
from __future__ import annotations

import logging
from typing import Dict

import pandas as pd

logger = logging.getLogger(__name__)

MIN_OBS = 10


def residual_edge(
    returns: pd.Series,
    factors: pd.DataFrame,
    *,
    maxlags: int = 5,
) -> Dict[str, object]:
    if returns is None or factors is None or factors.shape[1] == 0:
        return {"error": "no factor panel"}
    if len(returns) < MIN_OBS:
        return {"error": "insufficient observations"}

    data = pd.concat([returns.rename("ret"), factors], axis=1).dropna()
    if len(data) < MIN_OBS:
        return {"error": "insufficient overlapping observations"}

    try:
        import statsmodels.api as sm

        X = sm.add_constant(data[list(factors.columns)].astype(float))
        model = sm.OLS(data["ret"].astype(float), X).fit(
            cov_type="HAC", cov_kwds={"maxlags": int(maxlags)}
        )
    except Exception as exc:
        logger.warning("residual edge regression failed: %s", exc)
        return {"error": str(exc)}

    return {
        "alpha": float(model.params["const"]),
        "alpha_t": float(model.tvalues["const"]),
        "r2": float(model.rsquared),
        "n": int(model.nobs),
        "betas": {column: float(model.params[column]) for column in factors.columns},
        "tstats": {column: float(model.tvalues[column]) for column in factors.columns},
        "maxlags": int(maxlags),
    }
