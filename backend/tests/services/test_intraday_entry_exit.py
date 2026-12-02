"""Opening-range trigger and the exit plan it feeds.

The central rule: a *wick* through the range is not a trigger — only a completed
bar that CLOSES above it, inside the entry window.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pandas as pd
import pytest

from app.services.intraday.entry import detect_trigger, opening_range
from app.services.intraday.exit_plan import build_exit_plan


def bars(rows):
    """rows: (HH:MM, open, high, low, close)"""
    return pd.DataFrame([
        {
            "Date": f"2026-11-30 {clock}:00",
            "Open": o, "High": h, "Low": l, "Close": c, "Volume": 10_000,
        }
        for clock, o, h, l, c in rows
    ])


def opening_session():
    rows = []
    # 09:30-09:44 is the opening range: high 100.5, low 99.5
    for minute in range(30, 45):
        rows.append((f"09:{minute:02d}", 100.0, 100.5, 99.5, 100.0))
    return bars(rows)


def test_opening_range_uses_the_first_fifteen_minutes():
    or_high, or_low = opening_range(opening_session(), minutes=15)
    assert or_high == pytest.approx(100.5)
    assert or_low == pytest.approx(99.5)


def test_a_wick_above_the_range_is_not_a_trigger():
    frame = pd.concat([opening_session(), bars([
        ("09:45", 100.0, 101.5, 100.0, 100.2),   # high clears, close does not
    ])], ignore_index=True)
    state = detect_trigger(frame)
    assert state.triggered is False
    assert state.or_high == pytest.approx(100.5)


def test_the_first_bar_that_closes_above_the_range_triggers():
    frame = pd.concat([opening_session(), bars([
        ("09:45", 100.0, 101.0, 100.0, 100.2),
        ("09:46", 100.2, 101.5, 100.2, 101.0),
        ("09:47", 101.0, 102.0, 101.0, 101.8),   # later bar does not retrigger
    ])], ignore_index=True)
    state = detect_trigger(frame)
    assert state.triggered is True
    assert state.trigger_price == pytest.approx(101.0)
    assert state.trigger_time == "09:46"


def test_a_trigger_after_the_entry_window_is_ignored():
    frame = pd.concat([opening_session(), bars([
        ("15:31", 100.0, 103.0, 100.0, 102.0),
    ])], ignore_index=True)
    state = detect_trigger(frame, entry_end="15:30")
    assert state.triggered is False


def test_a_date_indexed_frame_works_like_a_date_column():
    """DataService.get_candles returns a DatetimeIndex, not a Date column."""
    frame = pd.concat([opening_session(), bars([
        ("09:45", 100.0, 101.0, 100.0, 100.2),
        ("09:46", 100.2, 101.5, 100.2, 101.0),
    ])], ignore_index=True)
    indexed = frame.set_index(pd.to_datetime(frame["Date"])).drop(columns=["Date"])
    state = detect_trigger(indexed)
    assert state.triggered is True
    assert state.trigger_price == pytest.approx(101.0)


def test_no_trigger_before_the_range_completes():
    frame = bars([("09:40", 100.0, 101.0, 100.0, 100.9)])
    state = detect_trigger(frame, minutes=15)
    assert state.triggered is False


def test_or_mid_stop_sits_between_the_range_bounds():
    plan = build_exit_plan(entry=101.0, or_high=100.5, or_low=99.5, atr=1.0)
    assert plan.stop_mode == "or_mid"
    assert plan.stop_price == pytest.approx(100.0)
    assert plan.stop_price < 101.0


def test_targets_are_r_multiples_of_the_risk():
    plan = build_exit_plan(entry=101.0, or_high=100.5, or_low=99.5, atr=1.0,
                           r_targets=(1.0, 2.0))
    risk = 101.0 - plan.stop_price
    assert plan.targets == pytest.approx([101.0 + risk, 101.0 + 2 * risk])


def test_an_atr_stop_uses_the_atr_multiple():
    plan = build_exit_plan(entry=101.0, or_high=100.5, or_low=99.5, atr=1.0,
                           stop_mode="atr", atr_mult=1.5)
    assert plan.stop_price == pytest.approx(99.5)


def test_a_stop_at_or_above_entry_is_rejected():
    with pytest.raises(ValueError):
        build_exit_plan(entry=100.0, or_high=101.0, or_low=100.5, atr=1.0,
                        stop_mode="or_low")


def test_a_stop_inside_the_minimum_risk_floor_is_rejected():
    with pytest.raises(ValueError):
        build_exit_plan(entry=100.0, or_high=100.5, or_low=99.995, atr=1.0,
                        stop_mode="or_low", min_risk_pct=0.0005)


def test_flat_by_defaults_to_regular_close_and_accepts_an_early_close():
    regular = build_exit_plan(entry=101.0, or_high=100.5, or_low=99.5, atr=1.0)
    early = build_exit_plan(entry=101.0, or_high=100.5, or_low=99.5, atr=1.0,
                            flat_by="12:55")
    assert regular.flat_by == "15:55"
    assert early.flat_by == "12:55"
