"""SetupRotationStrategy: the four daily setups as a Strategy Lab strategy.

The masks must agree with the row-level detectors in
`app/services/intraday/setups.py` — these tests pin the vectorized versions to
hand-computed frames so the two implementations cannot drift apart.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import numpy as np
import pandas as pd
import pytest

from app.services.strategies.setup_rotation import (
    SETUP_WEIGHTS,
    SetupRotationStrategy,
    breakout_20d_mask,
    bull_flag_mask,
    oversold_rsi_mask,
    reclaim_ma20_mask,
    rsi,
    setup_score,
)


def _series(values):
    return pd.Series([float(v) for v in values])


# ── breakout_20d ─────────────────────────────────────────────────────

def test_breakout_fires_only_when_close_clears_the_prior_20_bar_high():
    closes = _series([100.0] * 25 + [101.0])
    mask = breakout_20d_mask(closes, lookback=20)
    assert bool(mask.iloc[-1]) is True
    assert not mask.iloc[:-1].any()


def test_breakout_does_not_fire_on_a_close_equal_to_the_prior_high():
    closes = _series([100.0] * 25 + [100.0])
    mask = breakout_20d_mask(closes, lookback=20)
    assert not mask.any()


def test_breakout_needs_a_full_lookback_of_history():
    mask = breakout_20d_mask(_series([100.0, 101.0, 102.0]), lookback=20)
    assert not mask.any()


# ── bull_flag ────────────────────────────────────────────────────────

def test_bull_flag_fires_after_a_run_and_a_tight_flag():
    run = [100 + 1.2 * i for i in range(10)]     # 100 -> 110.8, +10.8%
    flag = [110.8, 111.0, 110.7, 110.9, 110.8]   # last 5 bars stay tight
    mask = bull_flag_mask(_series(run + flag))
    assert bool(mask.iloc[-1]) is True


def test_bull_flag_rejects_a_choppy_flag():
    run = [100 + 1.2 * i for i in range(10)]
    flag = [110.8, 125.0, 105.0, 118.0, 110.8]   # range far above 5%
    mask = bull_flag_mask(_series(run + flag))
    assert not bool(mask.iloc[-1])


def test_bull_flag_needs_a_prior_run():
    flat = [100.0 + 0.1 * (i % 2) for i in range(15)]
    mask = bull_flag_mask(_series(flat))
    assert not mask.any()


# ── reclaim_ma20 ─────────────────────────────────────────────────────

def test_reclaim_fires_on_the_first_close_back_above_ma20():
    closes = _series([100.0] * 30 + [90.0, 105.0, 106.0])
    mask = reclaim_ma20_mask(closes, period=20)
    assert bool(mask.iloc[31]) is True       # 90 -> 105 crosses the MA
    assert not bool(mask.iloc[30])           # still below
    assert not bool(mask.iloc[32])           # already above the day before


def test_reclaim_needs_history():
    assert not reclaim_ma20_mask(_series([100.0] * 5), period=20).any()


# ── oversold_rsi ─────────────────────────────────────────────────────

def test_rsi_is_fifty_for_a_flat_series():
    assert rsi(_series([100.0] * 30)).iloc[-1] == pytest.approx(50.0)


def test_oversold_fires_in_a_downtrend():
    closes = _series([200 - i for i in range(30)])
    mask = oversold_rsi_mask(closes, period=14, threshold=30.0)
    assert bool(mask.iloc[-1]) is True


def test_oversold_does_not_fire_in_an_uptrend():
    closes = _series([100 + i for i in range(30)])
    assert not oversold_rsi_mask(closes, period=14, threshold=30.0).any()


# ── Score ────────────────────────────────────────────────────────────

def test_setup_score_is_the_weighted_sum_of_fired_setups():
    masks = {
        "breakout_20d": pd.Series([True, False, True]),
        "bull_flag": pd.Series([False, False, True]),
        "reclaim_ma20": pd.Series([False, True, False]),
        "oversold_rsi": pd.Series([False, False, False]),
    }
    score = setup_score(masks)
    assert score.tolist() == pytest.approx([
        SETUP_WEIGHTS["breakout_20d"],
        SETUP_WEIGHTS["reclaim_ma20"],
        SETUP_WEIGHTS["breakout_20d"] + SETUP_WEIGHTS["bull_flag"],
    ])


def test_setup_score_is_zero_when_nothing_fires():
    empty = {name: pd.Series([False, False]) for name in SETUP_WEIGHTS}
    assert setup_score(empty).tolist() == [0.0, 0.0]


# ── The Strategy ABC contract ────────────────────────────────────────

def test_rotation_config_matches_the_documented_defaults():
    cfg = SetupRotationStrategy().get_rotation_config()
    strategy = SetupRotationStrategy()
    assert strategy.max_holdings == 8
    assert cfg.min_hold_days == 3
    assert cfg.take_profit == pytest.approx(0.25)
    assert cfg.trailing_stop == pytest.approx(0.15)
    assert cfg.time_stop_days == 30
    assert cfg.cost_bps == pytest.approx(5.0)
    assert cfg.re_score_holdings is True
    assert strategy.sizing_pcts == pytest.approx(
        [0.20, 0.16, 0.14, 0.13, 0.12, 0.10, 0.08, 0.07]
    )
    assert sum(strategy.sizing_pcts) == pytest.approx(1.0)


def test_strategy_lab_discovers_the_class():
    from app.routers.strategy_lab import list_strategy_classes

    names = {item.name for item in list_strategy_classes()}
    assert "SetupRotationStrategy" in names


def test_unknown_config_keys_are_rejected():
    with pytest.raises(ValueError):
        SetupRotationStrategy(not_a_lever=1)
