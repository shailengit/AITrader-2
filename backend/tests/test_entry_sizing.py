"""Entry sizing weights for the backtest adapter.

The adapter used to weight new entries strictly by score (or score squared).
`equal` is a third option for strategies that want fixed per-slot sizing, which
is how the live runner already allocates (`sizing_pcts`). Equal weight is
per SLOT, not per entry bought today: buying one name into three slots puts a
third of the portfolio into it and leaves the rest in cash.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app.services.strategy_backtest_adapter import entry_weights


def test_equal_weights_one_slot_each():
    assert entry_weights([0.1, 0.2, 0.3], "equal", slots=3) == pytest.approx(
        [1 / 3, 1 / 3, 1 / 3])


def test_equal_weights_one_entry_into_three_slots_uses_one_slot():
    """The remaining slots stay in cash; this is what the live runner does."""
    assert entry_weights([0.9], "equal", slots=3) == pytest.approx([1 / 3])


def test_equal_weights_ignore_score_magnitude():
    assert entry_weights([1e-9, 0.0, 0.0], "equal", slots=3) == pytest.approx(
        [1 / 3, 1 / 3, 1 / 3])


def test_linear_weights_are_unchanged():
    assert entry_weights([0.6, 0.3, 0.1], "linear", slots=3) == pytest.approx(
        [0.6, 0.3, 0.1])


def test_score_squared_weights_are_unchanged():
    weights = entry_weights([0.6, 0.3, 0.1], "score_squared", slots=3)
    total = 0.6 ** 2 + 0.3 ** 2 + 0.1 ** 2
    assert weights == pytest.approx([0.36 / total, 0.09 / total, 0.01 / total])


def test_no_scores_means_no_weights():
    assert entry_weights([], "linear", slots=3) == []


def test_all_non_positive_scores_give_zero_weights():
    assert entry_weights([0.0, -0.1], "linear", slots=3) == [0.0, 0.0]


def test_equal_with_no_slots_is_all_zero():
    assert entry_weights([0.5], "equal", slots=0) == [0.0]
