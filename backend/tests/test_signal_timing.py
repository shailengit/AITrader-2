"""Signal/execution timing contract.

The adapter already fills at the next open and charges `cost_bps`. What was
missing is the declaration side: how many bars of warm-up to ignore, when the
evaluation window actually starts, and whether the strategy intentionally delays
its own signals. Undeclared timing is how lookahead creeps into a backtest.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app.services.strategy_base import RotationConfig, signal_lookup_index, validate_timing_config

DATES = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-27", "2026-11-30"]


def test_default_config_uses_todays_signals():
    cfg = RotationConfig()
    assert signal_lookup_index(DATES, 2, cfg) == 2


def test_warmup_bars_gate_the_first_entries():
    cfg = RotationConfig(warmup_bars=2)
    assert signal_lookup_index(DATES, 0, cfg) is None
    assert signal_lookup_index(DATES, 1, cfg) is None
    assert signal_lookup_index(DATES, 2, cfg) == 2


def test_evaluation_start_date_gates_earlier_entries():
    cfg = RotationConfig(evaluation_start_date="2026-11-25")
    assert signal_lookup_index(DATES, 1, cfg) is None
    assert signal_lookup_index(DATES, 2, cfg) == 2


def test_a_declared_delay_uses_the_earlier_signal_date():
    cfg = RotationConfig(intentional_signal_delay_bars=2)
    assert signal_lookup_index(DATES, 3, cfg) == 1


def test_a_delay_longer_than_history_has_no_signal():
    cfg = RotationConfig(intentional_signal_delay_bars=5)
    assert signal_lookup_index(DATES, 2, cfg) is None


def test_negative_timing_values_are_rejected():
    with pytest.raises(ValueError):
        validate_timing_config(RotationConfig(warmup_bars=-1))
    with pytest.raises(ValueError):
        validate_timing_config(RotationConfig(intentional_signal_delay_bars=-1))


def test_a_malformed_evaluation_date_is_rejected():
    with pytest.raises(ValueError):
        validate_timing_config(RotationConfig(evaluation_start_date="25/11/2026"))


def test_a_well_formed_config_validates():
    validate_timing_config(
        RotationConfig(
            warmup_bars=5,
            evaluation_start_date="2026-01-02",
            intentional_signal_delay_bars=1,
        )
    )
