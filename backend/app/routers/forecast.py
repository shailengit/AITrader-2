"""Forecast endpoints."""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.forecaster.service import (
    accuracy_summary,
    models_info,
    recent_outcomes,
    run_forecast,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/forecast", tags=["Forecast"])


class ForecastRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=10)
    as_of: Optional[date] = None
    horizon: int = Field(default=20, ge=1, le=120)
    model: str = Field(default="auto", pattern="^(auto|naive|kronos)$")
    sample_count: Optional[int] = Field(default=None, ge=1, le=500)
    seed: int = 19
    model_size: str = Field(default="small", pattern="^(mini|small|base)$")
    use_cache: bool = True


@router.post("/run")
def forecast(request: ForecastRequest) -> dict:
    try:
        return run_forecast(
            request.ticker.upper(),
            as_of=(request.as_of or date.today()).isoformat(),
            horizon=request.horizon,
            model=request.model,
            sample_count=request.sample_count,
            seed=request.seed,
            model_size=request.model_size,
            use_cache=request.use_cache,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/models")
def models() -> dict:
    return {"models": models_info()}


@router.get("/health")
def health() -> dict:
    models = models_info()
    return {
        "kronos_available": any(
            item["available"] for item in models if item["name"].startswith("kronos")
        ),
        "naive_available": True,
    }


@router.get("/runs")
def runs(limit: int = Query(default=50, ge=1, le=200), ticker: Optional[str] = None) -> dict:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        params = {"limit": limit}
        clause = ""
        if ticker:
            clause = "WHERE ticker = :ticker"
            params["ticker"] = ticker.upper()
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id::text, ticker, as_of_date::text, model, pred_len, "
                    "sample_count, device, latency_ms, created_at "
                    f"FROM forecast_run {clause} ORDER BY created_at DESC LIMIT :limit"
                ),
                params,
            ).mappings().all()
        return {"runs": [dict(row) for row in rows]}
    except Exception as exc:
        logger.warning("forecast run listing failed: %s", exc)
        return {"runs": [], "degraded": True}


@router.get("/runs/{run_id}")
def run_detail(run_id: str) -> dict:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            run = conn.execute(
                text(
                    "SELECT id::text, ticker, as_of_date::text, model, pred_len, "
                    "sample_count, device, latency_ms, meta, created_at "
                    "FROM forecast_run WHERE id::text = :rid"
                ),
                {"rid": run_id},
            ).mappings().first()
            if run is None:
                raise HTTPException(status_code=404, detail="forecast run not found")
            points = conn.execute(
                text(
                    "SELECT step, mean, p05, p50, p95 FROM forecast_point "
                    "WHERE run_id::text = :rid ORDER BY step"
                ),
                {"rid": run_id},
            ).mappings().all()
        return {"run": dict(run), "points": [dict(row) for row in points]}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("forecast detail failed: %s", exc)
        raise HTTPException(status_code=503, detail="forecast store unavailable") from exc


@router.get("/accuracy")
def accuracy(
    experiment: Optional[str] = None,
    horizon: Optional[int] = None,
    limit: int = 50,
) -> dict:
    return {
        "summary": accuracy_summary(experiment=experiment, horizon=horizon),
        "recent": recent_outcomes(experiment=experiment, horizon=horizon, limit=limit),
    }
