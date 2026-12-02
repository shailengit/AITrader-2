"""Scoring a forecast against what actually happened.

The questions that decide whether Kronos is worth using:
  * did the median call the direction right?
  * how far off was the median close?
  * did the realized path land inside the p05-p95 band (calibration)?
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from app.services.forecaster.evaluate import evaluate_forecast, summarize_outcomes


def result(last_close=100.0, p50=(101.0, 102.0, 103.0), p05=(99.0, 98.0, 97.0),
           p95=(103.0, 104.0, 105.0), direction_prob=0.7, model="kronos-small"):
    return {
        "last_close": last_close,
        "p50": list(p50),
        "p05": list(p05),
        "p95": list(p95),
        "point": list(p50),
        "direction_prob": direction_prob,
        "model": model,
        "horizon": len(p50),
    }


def test_a_correct_up_call_scores_a_direction_hit():
    out = evaluate_forecast(result(), realized=[101.5, 102.5, 104.0])
    assert out["direction_hit"] is True


def test_a_wrong_up_call_scores_a_miss():
    out = evaluate_forecast(result(), realized=[99.0, 97.0, 96.0])
    assert out["direction_hit"] is False


def test_direction_is_measured_against_the_last_close_not_zero():
    out = evaluate_forecast(
        result(last_close=200.0, p50=(201.0,), direction_prob=0.6),
        realized=[199.0],
    )
    assert out["direction_hit"] is False


def test_mae_is_reported_as_a_percentage_of_the_realized_close():
    out = evaluate_forecast(result(), realized=[101.0, 102.0, 105.0])
    assert out["mae_pct"] == pytest.approx(abs(103.0 - 105.0) / 105.0, rel=1e-9)


def test_a_path_inside_the_band_is_covered():
    out = evaluate_forecast(result(), realized=[101.0, 102.0, 103.0])
    assert out["inside_band"] is True
    assert out["band_coverage"] == pytest.approx(1.0)


def test_a_path_outside_the_band_is_not_covered():
    out = evaluate_forecast(result(), realized=[120.0, 121.0, 122.0])
    assert out["inside_band"] is False
    assert out["band_coverage"] == pytest.approx(0.0)


def test_partial_coverage_is_counted_per_step():
    out = evaluate_forecast(result(), realized=[101.0, 90.0, 103.0])
    assert out["band_coverage"] == pytest.approx(2 / 3)


def test_a_band_that_widens_with_horizon_is_handled_step_by_step():
    out = evaluate_forecast(
        result(p50=(100.0, 100.0), p05=(95.0, 50.0), p95=(105.0, 150.0)),
        realized=[101.0, 120.0],
    )
    assert out["band_coverage"] == pytest.approx(1.0)


def test_realized_length_must_match_the_horizon():
    with pytest.raises(ValueError):
        evaluate_forecast(result(), realized=[101.0])


def test_summaries_report_hit_rate_coverage_and_error_per_model():
    rows = [
        {"model": "kronos-small", "direction_hit": True, "band_coverage": 0.8, "mae_pct": 0.02},
        {"model": "kronos-small", "direction_hit": False, "band_coverage": 0.6, "mae_pct": 0.04},
        {"model": "naive_drift", "direction_hit": True, "band_coverage": 0.9, "mae_pct": 0.03},
    ]
    summary = summarize_outcomes(rows)
    assert summary["kronos-small"]["n"] == 2
    assert summary["kronos-small"]["hit_rate"] == pytest.approx(0.5)
    assert summary["kronos-small"]["coverage"] == pytest.approx(0.7)
    assert summary["naive_drift"]["hit_rate"] == pytest.approx(1.0)


def test_an_empty_outcome_set_summarises_to_nothing():
    assert summarize_outcomes([]) == {}
