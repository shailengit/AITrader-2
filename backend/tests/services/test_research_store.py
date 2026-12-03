"""Persistence of factor-IC and residual-edge results.

The tables exist so research results survive the request that produced them.
These tests pin the pure row-builders (what gets stored) and, separately, that
the endpoints delegate the write — no test touches the production tables.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from app.services.edge.residual import residual_edge
from app.services.edge.store import residual_rows
from app.services.factors.store import ic_rows


def test_ic_rows_carry_the_window_and_skip_empty_benches():
    result = {
        "as_of": "2026-11-30",
        "start": "2025-07-18",
        "horizon": 5,
        "universe_size": 100,
        "factors": {
            "mom_20": {"ic_mean": 0.031, "ic_std": 0.11, "icir": 0.28, "n": 240},
            "rsi_14": {"ic_mean": -0.01, "ic_std": 0.09, "icir": -0.11, "n": 240},
            "dead": {"ic_mean": 0.0, "ic_std": 0.0, "icir": 0.0, "n": 0},
        },
    }
    rows = ic_rows(result)
    assert [row["factor"] for row in rows] == ["mom_20", "rsi_14"]
    assert rows[0]["start_date"] == "2025-07-18"
    assert rows[0]["end_date"] == "2026-11-30"
    assert rows[0]["horizon"] == 5
    assert rows[0]["ic_mean"] == pytest.approx(0.031)
    assert rows[0]["n"] == 240


def test_ic_rows_handle_an_empty_result():
    assert ic_rows({"factors": {}}) == []
    assert ic_rows({}) == []


def test_residual_edge_reports_a_t_stat_per_factor():
    import pandas as pd

    factor = pd.Series([0.01 * ((-1) ** i) for i in range(30)])
    returns = pd.Series([0.001 + 0.001 * ((-1) ** i) for i in range(30)])
    result = residual_edge(returns, pd.DataFrame({"f": factor}), maxlags=5)
    assert "tstats" in result
    assert "f" in result["tstats"]
    assert result["tstats"]["f"] == pytest.approx(result["alpha_t"])


def test_residual_rows_store_one_row_per_factor():
    result = {
        "r2": 0.42,
        "maxlags": 5,
        "betas": {"f1": 0.8, "f2": -0.3},
        "tstats": {"f1": 3.1, "f2": -1.2},
    }
    rows = residual_rows(result)
    assert [row["factor"] for row in rows] == ["f1", "f2"]
    assert rows[0]["beta"] == pytest.approx(0.8)
    assert rows[0]["tstat"] == pytest.approx(3.1)
    assert rows[0]["hac_lag"] == 5
    assert rows[0]["r2"] == pytest.approx(0.42)


def test_residual_rows_ignore_an_error_result():
    assert residual_rows({"error": "no factor panel"}) == []


def test_non_finite_numbers_are_stored_as_null():
    """A perfectly collinear factor yields NaN t-stats; NaN is not a measurement."""
    nan = float("nan")
    result = {"r2": 1.0, "maxlags": 5, "betas": {"f": 0.5}, "tstats": {"f": nan}}
    row = residual_rows(result)[0]
    assert row["tstat"] is None

    ic = ic_rows({"as_of": "2026-11-30", "start": "2025-07-18", "horizon": 5,
                  "factors": {"f": {"ic_mean": nan, "ic_std": 0.1, "icir": nan, "n": 10}}})
    assert ic[0]["ic_mean"] is None
    assert ic[0]["icir"] is None
    assert ic[0]["ic_std"] == pytest.approx(0.1)


def test_run_ic_reports_the_panel_window(monkeypatch):
    from app.services.factors import bench

    monkeypatch.setattr(bench, "_daily", lambda ticker, as_of: None)
    out = bench.run_ic(["AAPL"], as_of="2026-11-30")
    assert out["as_of"] == "2026-11-30"
    assert out["start"] == "2025-07-18"
