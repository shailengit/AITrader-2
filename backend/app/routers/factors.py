"""Factors and edge-research endpoints."""
from __future__ import annotations

import logging
from datetime import date
from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.edge.residual import residual_edge
from app.services.edge.reviewer import CRITERIA, review
from app.services.edge.store import persist_residual
from app.services.factors.bench import run_ic
from app.services.factors.definitions import FACTORS
from app.services.factors.store import persist_ic

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Factors & Edge"])


@router.get("/factors")
def factors() -> dict:
    return {
        "factors": [
            {
                "name": spec.name,
                "family": spec.family,
                "direction": spec.direction,
                "description": spec.description,
            }
            for spec in FACTORS.values()
        ]
    }


class IcRequest(BaseModel):
    tickers: Optional[List[str]] = Field(default=None, max_length=500)
    as_of: Optional[date] = None
    factor_names: Optional[List[str]] = None
    horizon: int = Field(default=5, ge=1, le=60)
    universe_limit: int = Field(default=100, ge=10, le=500)
    persist: bool = Field(
        default=True,
        description="Write one factor_ic row per factor (failed writes never fail the run).",
    )


@router.post("/factors/ic")
def factor_ic(request: IcRequest) -> dict:
    try:
        result = run_ic(
            request.tickers,
            as_of=(request.as_of or date.today()).isoformat(),
            factor_names=request.factor_names,
            horizon=request.horizon,
            universe_limit=request.universe_limit,
        )
    except KeyError as exc:
        raise HTTPException(status_code=422, detail=f"unknown factor: {exc}") from exc
    if request.persist:
        result["persisted"] = persist_ic(result)
    return result


@router.get("/edge/criteria")
def criteria() -> dict:
    return {
        "criteria": [
            {"key": key, "label": spec.label, "weight": spec.weight}
            for key, spec in CRITERIA.items()
        ]
    }


class ReviewRequest(BaseModel):
    draft: Dict


@router.post("/edge/review")
def edge_review(request: ReviewRequest) -> dict:
    return review(request.draft)


@router.get("/edge/pipeline")
def edge_pipeline(limit: int = 20) -> dict:
    from app.services.edge.pipeline import run_pipeline

    return {"candidates": run_pipeline(limit)}


MAX_RESIDUAL_POINTS = 5000
MIN_RESIDUAL_POINTS = 10
MAX_RESIDUAL_FACTORS = 32


class ResidualRequest(BaseModel):
    returns: List[float]
    factors: Dict[str, List[float]]
    maxlags: int = Field(default=5, ge=0, le=50)
    persist: bool = Field(
        default=True,
        description="Write one edge_residual row per factor (failed writes never fail the run).",
    )


@router.post("/edge/residual")
def edge_residual(request: ResidualRequest) -> dict:
    import pandas as pd

    points = len(request.returns)
    if not MIN_RESIDUAL_POINTS <= points <= MAX_RESIDUAL_POINTS:
        raise HTTPException(
            status_code=422,
            detail=f"returns must contain {MIN_RESIDUAL_POINTS}-{MAX_RESIDUAL_POINTS} points",
        )
    if not 1 <= len(request.factors) <= MAX_RESIDUAL_FACTORS:
        raise HTTPException(
            status_code=422,
            detail=f"1-{MAX_RESIDUAL_FACTORS} factors are allowed",
        )
    if any(len(values) != points for values in request.factors.values()):
        raise HTTPException(status_code=422, detail="all series must have the same length")
    result = residual_edge(
        pd.Series(request.returns, name="ret"),
        pd.DataFrame(request.factors),
        maxlags=request.maxlags,
    )
    if result.get("error"):
        raise HTTPException(status_code=422, detail=str(result["error"]))
    if request.persist:
        result["persisted"] = persist_residual(result)
    return result
