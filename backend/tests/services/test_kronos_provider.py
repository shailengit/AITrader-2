"""Kronos provider: disabled by default, vendored and lazily imported."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pandas as pd
import pytest

from app.services.forecaster.kronos import (
    KronosProvider,
    availability,
    kronos_enabled,
)


def test_kronos_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_KRONOS", raising=False)
    ok, reason = availability()
    assert ok is False
    assert "ENABLE_KRONOS" in reason
    with pytest.raises(RuntimeError):
        KronosProvider()


def test_the_flag_is_parsed_explicitly(monkeypatch):
    monkeypatch.setenv("ENABLE_KRONOS", "1")
    assert kronos_enabled() is True
    monkeypatch.setenv("ENABLE_KRONOS", "false")
    assert kronos_enabled() is False
    monkeypatch.setenv("ENABLE_KRONOS", "yes")
    assert kronos_enabled() is True


def test_the_vendored_model_imports():
    from app.services.forecaster._vendor.kronos import (  # noqa: F401
        Kronos,
        KronosPredictor,
        KronosTokenizer,
    )


@pytest.mark.skipif(
    os.getenv("RUN_KRONOS_TESTS") != "1",
    reason="set RUN_KRONOS_TESTS=1 to download weights and run Kronos",
)
def test_kronos_produces_the_requested_number_of_paths(monkeypatch):
    monkeypatch.setenv("ENABLE_KRONOS", "1")
    frame = pd.DataFrame(
        {
            "Open": [100 + 0.2 * i for i in range(90)],
            "High": [101 + 0.2 * i for i in range(90)],
            "Low": [99 + 0.2 * i for i in range(90)],
            "Close": [100 + 0.2 * i for i in range(90)],
            "Volume": [1_000_000] * 90,
        },
        index=pd.bdate_range("2026-06-01", periods=90),
    )
    provider = KronosProvider(model_size="small", device="cpu")
    result = provider.forecast("AAA", frame, horizon=4, sample_count=2, seed=7)
    assert len(result.paths) == 2
    assert all(len(path) == 4 for path in result.paths)
    assert result.model == "kronos-small"
