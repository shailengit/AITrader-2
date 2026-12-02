"""Intraday ATR for stop placement."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pandas as pd
import pytest

from app.services.intraday.indicators import average_true_range


def frame(highs, lows, closes):
    return pd.DataFrame({"High": highs, "Low": lows, "Close": closes})


def test_atr_of_constant_bars_is_the_bar_range():
    values = frame([101, 101, 101], [99, 99, 99], [100, 100, 100])
    assert average_true_range(values, period=14) == pytest.approx(2.0)


def test_atr_accounts_for_a_gap_from_the_previous_close():
    values = frame([101, 110], [99, 109], [100, 109.5])
    assert average_true_range(values, period=1) == pytest.approx(10.0)


def test_atr_needs_at_least_two_bars():
    assert average_true_range(frame([101], [99], [100])) is None
