"""Bootstrap replay (“Time Machine”) over historical intraday sessions.

This is a simulation, not a backtest: it resamples past bar shapes to ask whether
the stop/target pair is better than a coin flip. Stop is checked before target
inside every bar, which is the conservative assumption.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pandas as pd
import pytest

from app.services.intraday.simulator import simulate_paths


def session(opens, highs, lows, closes):
    return pd.DataFrame({"Open": opens, "High": highs, "Low": lows, "Close": closes})


RISING = session([10, 11], [11.5, 12.5], [9.8, 10.8], [11, 12])
FALLING = session([10, 9], [10.2, 9.2], [8.5, 7.5], [9, 8])
SPANS_BOTH = session([10], [12], [8], [10])


def test_rising_pool_hits_the_target_every_time():
    result = simulate_paths(
        [RISING] * 25, entry=10.0, stop=9.0, target=11.0,
        n_paths=200, seed=19,
    )
    assert result.status == "ok"
    assert result.hit_rate == pytest.approx(1.0)


def test_falling_pool_hits_the_stop_every_time():
    result = simulate_paths(
        [FALLING] * 25, entry=10.0, stop=9.0, target=11.0,
        n_paths=200, seed=19,
    )
    assert result.hit_rate == pytest.approx(0.0)


def test_stop_wins_when_a_single_bar_spans_both_levels():
    result = simulate_paths(
        [SPANS_BOTH] * 25, entry=10.0, stop=9.0, target=11.0,
        n_paths=100, seed=19,
    )
    assert result.hit_rate == pytest.approx(0.0)


def test_breakeven_hit_rate_matches_the_reward_risk_ratio():
    result = simulate_paths(
        [RISING] * 25, entry=10.0, stop=9.0, target=12.0,
        n_paths=50, seed=19,
    )
    assert result.breakeven_hit_rate == pytest.approx(1 / 3)


def test_the_same_seed_reproduces_the_same_result():
    sessions = [RISING, FALLING] * 15
    first = simulate_paths(sessions, entry=10.0, stop=9.0, target=11.0, n_paths=500, seed=19)
    second = simulate_paths(sessions, entry=10.0, stop=9.0, target=11.0, n_paths=500, seed=19)
    assert first.median_final == second.median_final
    assert first.hit_rate == second.hit_rate


def test_too_few_sessions_is_reported_as_insufficient_data():
    result = simulate_paths([RISING, FALLING], entry=10.0, stop=9.0, target=11.0)
    assert result.status == "insufficient_data"
    assert result.hit_rate is None


def test_a_stop_above_entry_is_rejected():
    with pytest.raises(ValueError):
        simulate_paths([RISING] * 25, entry=10.0, stop=10.0, target=11.0)
