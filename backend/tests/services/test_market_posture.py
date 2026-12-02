"""Market posture: breadth, follow-through, distribution days, top risk.

Pure functions over price series. The service layer later feeds them a panel from
`sp1500_1d`; these tests pin the rules with synthetic data.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pandas as pd
import pytest

from app.services.markov.market_posture import (
    breadth_scores,
    composite_breadth_score,
    distribution_days,
    follow_through_day,
    pct_above_ma,
    top_risk,
    uptrend_ratio,
)


def series(values):
    return pd.Series([float(v) for v in values])


def index_bars(closes, volumes):
    return pd.DataFrame({
        "Close": [float(c) for c in closes],
        "Volume": [float(v) for v in volumes],
    })


def test_pct_above_ma20_counts_strictly_above_only():
    panel = {
        "A": series([100] * 19 + [110]),   # above (110 > 100.5)
        "B": series([100] * 20),            # equal, not above
        "C": series([100] * 19 + [90]),     # below
        "D": series([100] * 20),
    }
    assert pct_above_ma(panel, window=20) == pytest.approx(25.0)


def test_pct_above_ma_ignores_short_history():
    panel = {"A": series([100] * 5), "B": series([100] * 19 + [110])}
    assert pct_above_ma(panel, window=20) == pytest.approx(100.0)


def test_breadth_scores_are_the_three_percentages_and_a_weighted_composite():
    panel = {
        "A": series([100] * 199 + [110]),
        "B": series([100] * 200),
    }
    pct20, pct50, pct200, score = breadth_scores(panel)
    assert pct20 == pytest.approx(50.0)
    assert pct50 == pytest.approx(50.0)
    assert pct200 == pytest.approx(50.0)
    assert score == pytest.approx(50.0)


def test_composite_breadth_weights_short_average_most():
    assert composite_breadth_score(100.0, 50.0, 0.0) == pytest.approx(55.0)


def test_uptrend_ratio_is_the_share_above_a_rising_ma50():
    rising = [100 + i for i in range(60)]
    falling = [160 - i for i in range(60)]
    panel = {"A": series(rising), "B": series(falling)}
    assert uptrend_ratio(panel) == pytest.approx(50.0)


def test_distribution_days_count_down_days_on_higher_volume():
    closes = [100, 99.5, 99.2, 99.4, 98.6, 98.4, 98.8, 98.0, 97.9, 98.3]
    volumes = [1000, 1200, 900, 800, 1300, 1100, 700, 1400, 900, 800]
    # down & higher volume: idx1, idx4, idx7
    assert distribution_days(index_bars(closes, volumes), lookback=25) == 3


def test_a_small_down_move_does_not_count_as_distribution():
    closes = [100, 99.95]      # -0.05%, below the 0.2% threshold
    volumes = [1000, 2000]
    assert distribution_days(index_bars(closes, volumes)) == 0


def test_follow_through_day_needs_day_four_plus_on_higher_volume():
    closes = [100] * 5 + [95, 94, 93, 92, 90] + [90.5, 91.0, 91.5, 93.3]
    volumes = [1000] * 10 + [900, 900, 900, 2000]
    date, status = follow_through_day(index_bars(closes, volumes))
    assert status == "confirmed"
    assert date == 13


def test_a_rally_without_a_strong_high_volume_day_is_not_confirmed():
    closes = [100] * 10 + [90] + [90.5, 91.0, 91.5, 92.0]
    volumes = [1000] * 15
    date, status = follow_through_day(index_bars(closes, volumes))
    assert status == "none"
    assert date is None


def test_top_risk_is_maximal_when_distribution_is_high_and_breadth_is_low():
    assert top_risk(distribution_count=6, breadth_score=0.0, index_below_ma50=True) == pytest.approx(100.0)


def test_top_risk_is_minimal_in_a_strong_tape():
    assert top_risk(distribution_count=0, breadth_score=100.0, index_below_ma50=False) == pytest.approx(0.0)


def test_filter_supported_drops_tickers_the_data_layer_cannot_read():
    from app.services.markov.posture_service import filter_supported

    assert filter_supported(["AAPL", "BRK-B", "BF.B", "spy", "aapl"]) == ["AAPL", "SPY"]


def test_normalize_row_matches_the_snapshot_shape():
    from app.services.markov.posture_service import normalize_row

    row = {
        "date": "2026-11-30",
        "breadth_score": 60.0,
        "pct_above_ma20": 65.0,
        "pct_above_ma50": 55.0,
        "pct_above_ma200": 50.0,
        "uptrend_ratio": 40.0,
        "ftd_date": "2026-11-20",
        "ftd_status": "confirmed",
        "distribution_count": 2,
        "top_signal": '{"top_risk": 22.0, "top_status": "LOW", '
                      '"distribution_status": "NORMAL", "universe_size": 500, "ratios": {}}',
    }
    out = normalize_row(row)
    assert out["as_of"] == "2026-11-30"
    assert out["top_risk"] == 22.0
    assert out["distribution_status"] == "NORMAL"
    assert out["universe_size"] == 500
