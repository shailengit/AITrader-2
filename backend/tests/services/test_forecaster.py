"""Forecast contracts, path aggregation, and the always-available baseline."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import numpy as np
import pandas as pd
import pytest

from app.services.forecaster.cache import ForecastCache
from app.services.forecaster.naive import NaiveDriftProvider
from app.services.forecaster.paths import summarize_paths


def bars(closes):
    return pd.DataFrame({
        "Open": closes, "High": [c * 1.01 for c in closes],
        "Low": [c * 0.99 for c in closes], "Close": closes,
        "Volume": [1_000_000] * len(closes),
    })


def test_flat_paths_have_zero_dispersion():
    result = summarize_paths(
        [[100.0, 100.0]] * 10, last_close=100.0, ticker="AAA",
        as_of="2026-11-30", model="naive", horizon=2,
    )
    assert result.p05 == [100.0, 100.0]
    assert result.p95 == [100.0, 100.0]
    assert result.point == [100.0, 100.0]
    assert result.direction_prob == 0.0


def test_direction_probability_counts_paths_ending_above_the_last_close():
    paths = [[101.0, 110.0], [99.0, 105.0], [98.0, 90.0], [97.0, 95.0]]
    result = summarize_paths(
        paths, last_close=100.0, ticker="AAA", as_of="2026-11-30",
        model="naive", horizon=2,
    )
    assert result.direction_prob == pytest.approx(0.5)


def test_quantiles_bracket_the_paths():
    paths = [[100.0], [110.0], [90.0], [105.0], [95.0]]
    result = summarize_paths(
        paths, last_close=100.0, ticker="AAA", as_of="2026-11-30",
        model="naive", horizon=1,
    )
    assert result.p05[0] <= result.p50[0] <= result.p95[0]
    assert result.point[0] == pytest.approx(100.0)


def test_empty_paths_are_rejected():
    with pytest.raises(ValueError):
        summarize_paths([], last_close=100.0, ticker="AAA", as_of="2026-11-30",
                        model="naive", horizon=1)


def test_paths_of_wrong_length_are_rejected():
    with pytest.raises(ValueError):
        summarize_paths([[100.0, 101.0]], last_close=100.0, ticker="AAA",
                        as_of="2026-11-30", model="naive", horizon=3)


def test_naive_provider_is_deterministic_for_a_seed():
    frame = bars([100 + 0.5 * i for i in range(120)])
    provider = NaiveDriftProvider()
    first = provider.forecast("AAA", frame, horizon=10, sample_count=50, seed=19)
    second = provider.forecast("AAA", frame, horizon=10, sample_count=50, seed=19)
    assert first.paths == second.paths
    assert first.p50 == second.p50


def test_naive_provider_starts_from_the_last_close_and_drifts_up():
    frame = bars([100 + 0.5 * i for i in range(120)])
    result = NaiveDriftProvider().forecast("AAA", frame, horizon=10, sample_count=300, seed=19)
    assert result.last_close == pytest.approx(frame["Close"].iloc[-1])
    assert result.direction_prob > 0.5     # positive drift history
    assert len(result.point) == 10


def test_naive_provider_needs_enough_history():
    with pytest.raises(ValueError):
        NaiveDriftProvider().forecast("AAA", bars([100.0] * 10), horizon=5)


def test_cache_roundtrip(tmp_path):
    cache = ForecastCache(root=tmp_path)
    payload = {"ticker": "AAA", "paths": [[1.0, 2.0]]}
    key = cache.key("AAA", "2026-11-30", "naive", 2, 10, 19)
    assert cache.get(key) is None
    cache.set(key, payload)
    assert cache.get(key) == payload


def test_cache_key_changes_with_inputs():
    cache = ForecastCache(root=os.path.join(os.path.dirname(__file__), "..", "..", "cache", "t"))
    a = cache.key("AAA", "2026-11-30", "naive", 20, 100, 19)
    b = cache.key("AAA", "2026-11-30", "naive", 21, 100, 19)
    assert a != b


def test_auto_falls_back_to_naive_when_kronos_is_disabled(monkeypatch):
    from app.services.forecaster.service import select_provider

    monkeypatch.delenv("ENABLE_KRONOS", raising=False)
    assert select_provider("auto").name == "naive_drift"
    assert select_provider("naive").name == "naive_drift"
    with pytest.raises(RuntimeError):
        select_provider("kronos")


class _StubProvider:
    def __init__(self, name, checkpoint=None):
        self.name = name
        self.checkpoint = checkpoint


def test_provider_identity_separates_base_from_finetuned(tmp_path):
    from app.services.forecaster.service import provider_identity

    base = provider_identity(_StubProvider("kronos"))
    weights = tmp_path / "model.pt"
    weights.write_bytes(b"v1")
    fine_tuned = provider_identity(_StubProvider("kronos", str(weights)))
    assert base != fine_tuned
    assert provider_identity(_StubProvider("kronos", str(weights))) == fine_tuned

    # Retraining at the same path must change the identity.
    weights.write_bytes(b"v2-longer")
    assert provider_identity(_StubProvider("kronos", str(weights))) != fine_tuned


def test_naive_identity_is_just_the_name():
    from app.services.forecaster.service import provider_identity

    assert provider_identity(_StubProvider("naive_drift")) == "naive_drift"
