"""Score a forecast against the realized price path."""
from __future__ import annotations

from typing import Dict, List, Sequence


def evaluate_forecast(result: Dict, realized: Sequence[float]) -> Dict[str, object]:
    horizon = int(result.get("horizon") or len(result.get("p50") or []))
    if len(realized) != horizon:
        raise ValueError(
            f"expected {horizon} realized closes, got {len(realized)}"
        )
    if horizon == 0:
        raise ValueError("empty forecast")

    last_close = float(result["last_close"])
    p50 = [float(value) for value in result["p50"]]
    p05 = [float(value) for value in result["p05"]]
    p95 = [float(value) for value in result["p95"]]
    realized_values = [float(value) for value in realized]

    median_final = p50[-1]
    realized_final = realized_values[-1]
    direction_hit = (median_final - last_close) * (realized_final - last_close) > 0
    mae_pct = (
        abs(median_final - realized_final) / realized_final if realized_final else None
    )
    covered = sum(
        1
        for low, high, actual in zip(p05, p95, realized_values)
        if low <= actual <= high
    )

    return {
        "model": result.get("model"),
        "horizon": horizon,
        "last_close": last_close,
        "forecast_median": median_final,
        "forecast_direction_prob": float(result.get("direction_prob") or 0.0),
        "realized_close": realized_final,
        "realized_return": realized_final / last_close - 1.0 if last_close else None,
        "direction_hit": bool(direction_hit),
        "mae_pct": mae_pct,
        "inside_band": bool(p05[-1] <= realized_final <= p95[-1]),
        "band_coverage": covered / horizon,
    }


def summarize_outcomes(rows: Sequence[Dict]) -> Dict[str, Dict[str, object]]:
    buckets: Dict[str, List[Dict]] = {}
    for row in rows:
        buckets.setdefault(str(row.get("model") or "unknown"), []).append(row)

    summary: Dict[str, Dict[str, object]] = {}
    for model, items in buckets.items():
        n = len(items)
        hits = sum(1 for item in items if item.get("direction_hit"))
        coverages = [float(item.get("band_coverage") or 0.0) for item in items]
        maes = [float(item.get("mae_pct") or 0.0) for item in items]
        inside = sum(1 for item in items if item.get("inside_band"))
        summary[model] = {
            "n": n,
            "hit_rate": round(hits / n, 4) if n else 0.0,
            "coverage": round(sum(coverages) / n, 4) if n else 0.0,
            "inside_band_rate": round(inside / n, 4) if n else 0.0,
            "mae_pct": round(sum(maes) / n, 6) if n else 0.0,
        }
    return summary
