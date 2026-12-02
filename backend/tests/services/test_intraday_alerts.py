"""Alert specs derived from a session plan.

Pure construction only: the delivery path is the shared `notify` service, and the
schedule is launchd. Levels are de-duplicated so a target equal to the trigger
does not ring twice.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.services.intraday.alerts import plan_alerts

TRIGGERED = {
    "ticker": "MSFT",
    "triggered": True,
    "flat_by": "15:55",
    "state": {"or_high": 495.5, "or_low": 493.0, "trigger_price": 495.5},
    "plan": {"stop_price": 494.2, "targets": [497.8, 499.1]},
}

WATCHING = {
    "ticker": "MSFT",
    "triggered": False,
    "flat_by": "15:55",
    "state": {"or_high": 495.5, "or_low": 493.0, "trigger_price": None},
    "plan": None,
}


def test_a_triggered_plan_alerts_on_trigger_stop_targets_and_flat_by():
    specs = plan_alerts(TRIGGERED)
    assert ("above", 495.5) in [(spec.kind, spec.level) for spec in specs]
    assert ("below", 494.2) in [(spec.kind, spec.level) for spec in specs]
    assert ("above", 497.8) in [(spec.kind, spec.level) for spec in specs]
    assert ("time", "15:55") in [(spec.kind, spec.at_time) for spec in specs]


def test_an_untriggered_plan_watches_the_opening_range_high():
    specs = plan_alerts(WATCHING)
    assert [(spec.kind, spec.level) for spec in specs] == [("above", 495.5)]


def test_duplicate_levels_are_dropped():
    duplicate = dict(TRIGGERED)
    duplicate["plan"] = {"stop_price": 495.5, "targets": [495.5]}
    specs = plan_alerts(duplicate)
    above = [spec for spec in specs if spec.kind == "above"]
    assert len(above) == 1


def test_an_early_close_moves_the_flat_by_alert():
    early = dict(TRIGGERED, flat_by="12:55")
    specs = plan_alerts(early)
    assert ("time", "12:55") in [(spec.kind, spec.at_time) for spec in specs]


def test_a_plan_without_state_produces_nothing():
    assert plan_alerts({"ticker": "MSFT", "state": None}) == []
