"""Factor definitions and the IC bench.

Factors are pure functions from bars to a Series aligned with the bars index.
The bench asks the only question that matters before adding another factor:
does it rank forward returns across tickers, consistently over time?
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import numpy as np
import pandas as pd
import pytest

from app.services.factors.definitions import FACTORS, get_factor
from app.services.factors.panel import forward_returns, ic_series, ic_summary


def bars(closes, volumes=None):
    n = len(closes)
    return pd.DataFrame({
        "Open": closes,
        "High": [c * 1.01 for c in closes],
        "Low": [c * 0.99 for c in closes],
        "Close": closes,
        "Volume": volumes or [1_000_000] * n,
    }, index=pd.bdate_range("2025-01-01", periods=n))


def test_the_registry_is_non_empty_and_has_unique_names():
    assert len(FACTORS) >= 12
    names = [spec.name for spec in FACTORS.values()]
    assert len(names) == len(set(names))


def test_every_factor_returns_a_series_aligned_with_the_bars():
    frame = bars([100 + i for i in range(90)])
    for name in FACTORS:
        series = get_factor(name)(frame)
        assert isinstance(series, pd.Series), name
        assert len(series) == len(frame), name


def test_unknown_factor_is_rejected():
    with pytest.raises(KeyError):
        get_factor("does_not_exist")


def test_momentum_is_positive_in_an_uptrend():
    frame = bars([100 + i for i in range(90)])
    mom = get_factor("mom_20")(frame)
    assert mom.iloc[-1] > 0


def test_rsi_is_high_in_an_uptrend_and_low_in_a_downtrend():
    assert get_factor("rsi_14")(bars([100 + i for i in range(60)])).iloc[-1] > 70
    assert get_factor("rsi_14")(bars([200 - i for i in range(60)])).iloc[-1] < 30


def test_price_to_ma20_is_above_one_in_an_uptrend():
    assert get_factor("price_to_ma20")(bars([100 + i for i in range(60)])).iloc[-1] > 1.0


def test_volume_ratio_detects_a_volume_surge():
    volumes = [1_000_000] * 59 + [10_000_000]
    ratio = get_factor("volume_ratio_5_20")(bars([100.0] * 60, volumes)).iloc[-1]
    assert ratio > 1.5


def test_max_drawdown_is_never_positive():
    drawdown = get_factor("max_drawdown_60")(bars([100 + i for i in range(90)]))
    assert drawdown.iloc[-1] <= 0


def test_forward_returns_match_the_horizon():
    closes = pd.DataFrame(
        {"A": [100, 101, 102, 103, 104], "B": [100, 100, 100, 100, 100]},
        index=pd.bdate_range("2026-01-01", periods=5),
    )
    fwd = forward_returns(closes, horizon=2)
    assert fwd["A"].iloc[0] == pytest.approx(102 / 100 - 1)
    assert np.isnan(fwd["A"].iloc[-1])
    assert fwd["B"].iloc[0] == pytest.approx(0.0)


def test_a_perfectly_ranked_factor_has_ic_near_one():
    dates = pd.bdate_range("2026-01-01", periods=30)
    tickers = [f"T{i}" for i in range(12)]
    rng = np.random.default_rng(7)
    returns = pd.DataFrame(rng.normal(0, 0.02, size=(30, 12)), index=dates, columns=tickers)
    closes = (1 + returns).cumprod() * 100
    fwd = forward_returns(closes, horizon=5)
    ic = ic_series(fwd, fwd)
    summary = ic_summary(ic)
    assert summary["ic_mean"] > 0.99
    assert summary["n"] >= 20


def test_an_inverted_factor_has_negative_ic():
    dates = pd.bdate_range("2026-01-01", periods=30)
    tickers = [f"T{i}" for i in range(12)]
    rng = np.random.default_rng(11)
    returns = pd.DataFrame(rng.normal(0, 0.02, size=(30, 12)), index=dates, columns=tickers)
    closes = (1 + returns).cumprod() * 100
    fwd = forward_returns(closes, horizon=5)
    ic = ic_series(-fwd, fwd)
    assert ic_summary(ic)["ic_mean"] < -0.99


def test_a_constant_factor_has_no_information():
    closes = pd.DataFrame(
        {"A": [100, 101, 102], "B": [100, 100, 100], "C": [99, 98, 97]},
        index=pd.bdate_range("2026-01-01", periods=3),
    )
    fwd = forward_returns(closes, horizon=1)
    factor = pd.DataFrame(1.0, index=fwd.index, columns=fwd.columns)
    summary = ic_summary(ic_series(factor, fwd))
    assert summary["n"] == 0
    assert summary["ic_mean"] == 0.0


def test_ic_from_frames_ranks_a_real_factor_positively():
    from app.services.factors.bench import ic_from_frames

    frames = {}
    for index, drift in enumerate([0.0005, 0.0010, 0.0015, 0.0020, 0.0025, 0.0030]):
        closes = [100.0 * np.exp(drift * t) for t in range(140)]
        frames[f"T{index}"] = bars(closes)
    results = ic_from_frames(frames, ["mom_20"], horizon=5)
    assert results["mom_20"]["ic_mean"] > 0.9
    assert results["mom_20"]["n"] > 50


def test_run_ic_clamps_a_caller_supplied_ticker_list(monkeypatch):
    from app.services.factors import bench

    seen = []
    monkeypatch.setattr(
        bench, "_daily", lambda ticker, as_of: seen.append(ticker) or None
    )
    symbols = [chr(65 + i) for i in range(20)]
    bench.run_ic(symbols, universe_limit=5, as_of="2026-11-30")
    assert len(seen) == 5


def test_run_ic_drops_invalid_and_duplicate_symbols(monkeypatch):
    from app.services.factors import bench

    seen = []
    monkeypatch.setattr(
        bench, "_daily", lambda ticker, as_of: seen.append(ticker) or None
    )
    bench.run_ic(["aapl", "AAPL", "BRK-B", ""], universe_limit=10, as_of="2026-11-30")
    assert seen == ["AAPL"]
