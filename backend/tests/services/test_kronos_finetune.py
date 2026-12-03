"""Corpus formatting and window sampling for Kronos fine-tuning."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import numpy as np
import pandas as pd
import pytest

from app.services.forecaster.finetune import (
    PRICE_COLUMNS,
    WindowSampler,
    load_corpus,
    to_corpus_frame,
)


def raw_frame(periods=200, start="2020-01-01"):
    return pd.DataFrame(
        {
            "Open": np.linspace(100, 200, periods),
            "High": np.linspace(101, 201, periods),
            "Low": np.linspace(99, 199, periods),
            "Close": np.linspace(100.5, 200.5, periods),
            "Volume": np.full(periods, 1_000_000.0),
        },
        index=pd.bdate_range(start, periods=periods),
    )


def test_corpus_frame_has_kronos_columns_and_amount():
    out = to_corpus_frame(raw_frame())
    assert list(out.columns) == ["timestamps", "open", "high", "low", "close", "volume", "amount"]
    expected = 1_000_000.0 * np.mean([100, 101, 99, 100.5])
    assert out["amount"].iloc[0] == pytest.approx(expected)


def test_load_corpus_respects_the_training_cutoff(tmp_path):
    frame = raw_frame(periods=300, start="2024-01-01")
    corpus = to_corpus_frame(frame)
    corpus.to_csv(tmp_path / "AAA.csv", index=False)

    full = load_corpus(str(tmp_path), max_files=1)
    cut = load_corpus(str(tmp_path), max_files=1, train_end="2024-07-01")
    assert len(full) == 1 and len(cut) == 1
    assert len(cut[0][1]) < len(full[0][1])


def test_window_sampler_normalises_and_clips(tmp_path):
    frame = to_corpus_frame(raw_frame(periods=200))
    frame.to_csv(tmp_path / "AAA.csv", index=False)
    corpus = load_corpus(str(tmp_path), max_files=1)

    sampler = WindowSampler(corpus, lookback=60, predict=5, seed=19)
    features, stamps = sampler.sample(4)
    assert features.shape == (4, 65, len(PRICE_COLUMNS))
    assert stamps.shape == (4, 65, 5)
    assert np.isfinite(features).all()
    assert features.min() >= -5.0 and features.max() <= 5.0


def test_window_sampler_rejects_a_tiny_window():
    with pytest.raises(ValueError):
        WindowSampler([], lookback=5, predict=5)
