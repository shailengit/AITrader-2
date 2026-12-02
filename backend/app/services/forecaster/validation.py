"""Backtest a forecast model against realized prices and persist the outcomes.

This is the evidence layer: run a matrix of (ticker, as-of date) forecasts, wait
for the horizon to pass, and score direction, error and band coverage. Only a
comparison of Kronos against the naive baseline over many pairs is meaningful.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.services.data_service import DataService
from app.services.forecaster.evaluate import evaluate_forecast, summarize_outcomes
from app.services.forecaster.service import run_forecast

logger = logging.getLogger(__name__)


def load_realized(ticker: str, as_of: str, horizon: int) -> Optional[Tuple[List[float], List[str]]]:
    start = (date.fromisoformat(as_of) + timedelta(days=1)).isoformat()
    end = (date.fromisoformat(as_of) + timedelta(days=max(horizon * 2, 20))).isoformat()
    try:
        frame = DataService.get_ohlcv_data(ticker, start, end, frequency="daily")
    except Exception as exc:
        logger.warning("realized bars failed for %s: %s", ticker, exc)
        return None
    if frame is None or len(frame) < horizon:
        return None
    window = frame.head(horizon)
    closes = [float(value) for value in window["Close"].tolist()]
    labels = [str(index)[:10] for index in window.index]
    return closes, labels


def persist_outcome(run_id: Optional[str], metrics: Dict, **columns) -> bool:
    if not run_id:
        return False
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO forecast_outcome "
                    "(run_id, horizon_end, realized_close, mae, direction_hit, experiment, model, "
                    " horizon, seed, ticker, as_of_date, last_close, forecast_median, "
                    " forecast_direction_prob, realized_return, mae_pct, inside_band, band_coverage) "
                    "VALUES (CAST(:run_id AS uuid), :horizon_end, :realized_close, :mae, "
                    "        :direction_hit, :experiment, :model, :horizon, :seed, :ticker, "
                    "        :as_of_date, :last_close, :forecast_median, :direction_prob, "
                    "        :realized_return, :mae_pct, :inside_band, :band_coverage) "
                    "ON CONFLICT (run_id) DO UPDATE SET "
                    "  direction_hit = EXCLUDED.direction_hit, mae_pct = EXCLUDED.mae_pct, "
                    "  inside_band = EXCLUDED.inside_band, band_coverage = EXCLUDED.band_coverage, "
                    "  evaluated_at = now()"
                ),
                {
                    "run_id": run_id,
                    "horizon_end": columns.get("horizon_end"),
                    "realized_close": metrics.get("realized_close"),
                    "mae": metrics.get("mae_pct"),
                    "direction_hit": metrics.get("direction_hit"),
                    "experiment": columns.get("experiment"),
                    "model": metrics.get("model"),
                    "horizon": metrics.get("horizon"),
                    "seed": columns.get("seed"),
                    "ticker": columns.get("ticker"),
                    "as_of_date": columns.get("as_of"),
                    "last_close": metrics.get("last_close"),
                    "forecast_median": metrics.get("forecast_median"),
                    "direction_prob": metrics.get("forecast_direction_prob"),
                    "realized_return": metrics.get("realized_return"),
                    "mae_pct": metrics.get("mae_pct"),
                    "inside_band": metrics.get("inside_band"),
                    "band_coverage": metrics.get("band_coverage"),
                },
            )
        return True
    except Exception as exc:
        logger.warning("forecast outcome persistence failed: %s", exc)
        return False


def run_validation(
    tickers: Sequence[str],
    dates: Sequence[str],
    *,
    horizon: int = 5,
    samples: int = 10,
    seeds: Sequence[int] = (19,),
    models: Sequence[str] = ("naive", "kronos"),
    model_size: str = "small",
    experiment: str = "kronos_eval",
    max_pairs: Optional[int] = None,
) -> Dict[str, object]:
    rows: List[Dict] = []
    skipped: List[Dict] = []
    pairs = [(ticker.upper(), as_of) for as_of in dates for ticker in tickers]
    if max_pairs:
        pairs = pairs[:max_pairs]

    for ticker, as_of in pairs:
        realized = load_realized(ticker, as_of, horizon)
        if realized is None:
            skipped.append({"ticker": ticker, "as_of": as_of, "reason": "insufficient realized data"})
            continue
        closes, labels = realized
        for model in models:
            for seed in seeds:
                # The naive baseline is free; give it many more paths so the
                # p05-p95 band is as well estimated as the expensive model's.
                count = 200 if model == "naive" else samples
                try:
                    result = run_forecast(
                        ticker,
                        as_of=as_of,
                        horizon=horizon,
                        model=model,
                        sample_count=count,
                        seed=seed,
                        model_size=model_size,
                        use_cache=False,
                    )
                except Exception as exc:
                    skipped.append(
                        {"ticker": ticker, "as_of": as_of, "model": model,
                         "seed": seed, "reason": str(exc)}
                    )
                    continue
                if result.get("error"):
                    skipped.append(
                        {"ticker": ticker, "as_of": as_of, "model": model,
                         "seed": seed, "reason": result["error"]}
                    )
                    continue
                metrics = evaluate_forecast(result, closes)
                persist_outcome(
                    result.get("run_id"),
                    metrics,
                    experiment=experiment,
                    seed=seed,
                    ticker=ticker,
                    as_of=as_of,
                    horizon_end=labels[-1],
                )
                rows.append(
                    {**metrics, "ticker": ticker, "as_of": as_of,
                     "seed": seed, "experiment": experiment}
                )

    return {
        "experiment": experiment,
        "horizon": horizon,
        "n": len(rows),
        "summary": summarize_outcomes(rows),
        "rows": rows,
        "skipped": skipped,
    }
