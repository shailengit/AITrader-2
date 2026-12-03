"""Run a forecast: provider selection, cache, and persistence."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import date, timedelta
from typing import Dict, Optional

from app.services.data_service import DataService
from app.services.forecaster.base import ForecastProvider
from app.services.forecaster.cache import ForecastCache
from app.services.forecaster.kronos import (
    KronosProvider,
    _checkpoint_fingerprint,
    availability,
    kronos_enabled,
)
from app.services.forecaster.naive import NaiveDriftProvider

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 400
DEFAULT_SAMPLES = {"naive": 200, "kronos": 5}


def select_provider(model: str, *, model_size: str = "small") -> ForecastProvider:
    model = (model or "auto").lower()
    if model == "naive":
        return NaiveDriftProvider()
    if model == "kronos":
        return KronosProvider(model_size=model_size)
    ok, _reason = availability()
    return KronosProvider(model_size=model_size) if ok else NaiveDriftProvider()


def provider_identity(provider: ForecastProvider) -> str:
    """Base and fine-tuned weights must never share a cache entry."""
    checkpoint = getattr(provider, "checkpoint", None)
    if not checkpoint:
        return provider.name
    return f"{provider.name}:{_checkpoint_fingerprint(checkpoint)}"


def load_bars(ticker: str, as_of: str):
    start = (date.fromisoformat(as_of) - timedelta(days=LOOKBACK_DAYS)).isoformat()
    return DataService.get_ohlcv_data(ticker, start, as_of, frequency="daily")


def run_forecast(
    ticker: str,
    *,
    as_of: Optional[str] = None,
    horizon: int = 20,
    model: str = "auto",
    sample_count: Optional[int] = None,
    seed: int = 19,
    model_size: str = "small",
    use_cache: bool = True,
) -> Dict[str, object]:
    as_of = as_of or date.today().isoformat()
    ticker = ticker.upper()
    bars = load_bars(ticker, as_of)
    if bars is None or len(bars) < 30:
        return {"ticker": ticker, "as_of": as_of, "error": "insufficient history"}

    provider = select_provider(model, model_size=model_size)
    samples = sample_count or DEFAULT_SAMPLES.get(
        "kronos" if provider.name == "kronos" else "naive", 200
    )

    identity = provider_identity(provider)
    cache = ForecastCache()
    cache_key = cache.key(ticker, as_of, identity, horizon, samples, seed)
    if use_cache:
        cached = cache.get(cache_key)
        # Defence in depth: never serve an entry whose weights differ.
        if cached and (cached.get("meta") or {}).get("checkpoint", "") == (
            getattr(provider, "checkpoint", None) or ""
        ):
            return {**cached, "cached": True}

    result = provider.forecast(
        ticker, bars, horizon=horizon, sample_count=samples, seed=seed
    )
    payload = asdict(result)
    payload["model_identity"] = identity
    payload["run_id"] = persist_run(result, cache_key=cache_key)
    payload["stored"] = payload["run_id"] is not None
    payload["cached"] = False
    cache.set(cache_key, payload)
    return payload


def persist_run(result, *, cache_key: str) -> Optional[str]:
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        with SessionLocal() as session:
            run_id = session.execute(
                text(
                    "INSERT INTO forecast_run "
                    "(ticker, as_of_date, model, context_len, pred_len, sample_count, "
                    " device, latency_ms, cache_key, status, meta) "
                    "VALUES (:ticker, :as_of, :model, :context, :horizon, :samples, "
                    "        :device, :latency, :cache_key, 'completed', CAST(:meta AS jsonb)) "
                    "RETURNING id::text"
                ),
                {
                    "ticker": result.ticker,
                    "as_of": result.as_of,
                    "model": result.model,
                    "context": int(result.meta.get("context_bars", 0) or 0),
                    "horizon": result.horizon,
                    "samples": int(result.meta.get("sample_count", len(result.paths))),
                    "device": result.device,
                    "latency": result.latency_ms,
                    "cache_key": cache_key,
                    "meta": json.dumps(result.meta, default=str),
                },
            ).scalar()

            for index, path in enumerate(result.paths[:200]):
                session.execute(
                    text(
                        "INSERT INTO forecast_path (run_id, path_index, prices) "
                        "VALUES (CAST(:run_id AS uuid), :idx, CAST(:prices AS jsonb))"
                    ),
                    {"run_id": run_id, "idx": index, "prices": json.dumps(path)},
                )

            for step in range(result.horizon):
                session.execute(
                    text(
                        "INSERT INTO forecast_point "
                        "(run_id, step, mean, p05, p50, p95) "
                        "VALUES (CAST(:run_id AS uuid), :step, :mean, :p05, :p50, :p95)"
                    ),
                    {
                        "run_id": run_id,
                        "step": step,
                        "mean": result.point[step],
                        "p05": result.p05[step],
                        "p50": result.p50[step],
                        "p95": result.p95[step],
                    },
                )
            session.commit()
            return run_id
    except Exception as exc:
        logger.warning("forecast persistence failed: %s", exc)
        return None


def models_info() -> list:
    ok, reason = availability()
    return [
        {
            "name": "naive_drift",
            "available": True,
            "description": "GBM baseline over the last 60 sessions.",
        },
        {
            "name": "kronos-small",
            "available": ok,
            "description": "Kronos foundation model (24.7M params).",
            "reason": reason,
        },
        {
            "name": "kronos-mini",
            "available": ok and kronos_enabled(),
            "description": "Kronos foundation model (4.1M params, 2048 context).",
            "reason": reason,
        },
    ]


def _latest_experiment() -> Optional[str]:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT experiment FROM forecast_outcome "
                    "WHERE experiment IS NOT NULL ORDER BY evaluated_at DESC LIMIT 1"
                )
            ).first()
        return row[0] if row else None
    except Exception:
        return None


def accuracy_summary(
    *,
    experiment: Optional[str] = None,
    horizon: Optional[int] = None,
    model: Optional[str] = None,
) -> dict:
    """Aggregate realized outcomes for the forecast accuracy panel."""
    from app.services.forecaster.evaluate import summarize_outcomes

    try:
        from sqlalchemy import text

        from app.db.database import engine

        experiment = experiment or _latest_experiment()
        clauses = ["direction_hit IS NOT NULL"]
        params: dict = {}
        if experiment:
            clauses.append("experiment = :experiment")
            params["experiment"] = experiment
        if horizon:
            clauses.append("horizon = :horizon")
            params["horizon"] = horizon
        if model:
            clauses.append("model = :model")
            params["model"] = model
        where = " AND ".join(clauses)
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT model, direction_hit, band_coverage, mae_pct, inside_band "
                    f"FROM forecast_outcome WHERE {where}"
                ),
                params,
            ).mappings().all()
        return summarize_outcomes([dict(row) for row in rows])
    except Exception as exc:
        logger.warning("forecast accuracy read failed: %s", exc)
        return {}


def recent_outcomes(
    *, experiment: Optional[str] = None, horizon: Optional[int] = None, limit: int = 50
) -> list:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        experiment = experiment or _latest_experiment()
        clauses = []
        params: dict = {"limit": max(1, min(limit, 500))}
        if experiment:
            clauses.append("experiment = :experiment")
            params["experiment"] = experiment
        if horizon:
            clauses.append("horizon = :horizon")
            params["horizon"] = horizon
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT ticker, as_of_date::text, model, horizon, seed, direction_hit, "
                    "mae_pct, inside_band, band_coverage, realized_return, evaluated_at "
                    f"FROM forecast_outcome {where} ORDER BY evaluated_at DESC LIMIT :limit"
                ),
                params,
            ).mappings().all()
        return [dict(row) for row in rows]
    except Exception as exc:
        logger.warning("forecast outcomes read failed: %s", exc)
        return []
