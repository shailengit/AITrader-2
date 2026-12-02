"""Live guardrails: a frozen order mandate and a file-based kill switch."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from app.services.live.kill_switch import halt, is_halted, resume, status
from app.services.live.mandate import HardCaps, OrderIntent, check_order


def caps(**overrides):
    base = dict(
        max_order_notional=5_000.0,
        max_position_pct=0.10,
        max_daily_notional=20_000.0,
        allowed_sides=("buy", "sell"),
        universe=(),
        paper_only=True,
    )
    base.update(overrides)
    return HardCaps(**base)


def order(**overrides):
    base = dict(ticker="AAA", side="buy", qty=10, price=100.0)
    base.update(overrides)
    return OrderIntent(**base)


def test_a_within_mandate_order_is_approved():
    decision = check_order(caps(), order(), equity=100_000.0)
    assert decision.approved is True
    assert decision.reasons == []
    assert all(decision.checks.values())


def test_an_order_above_the_notional_cap_is_rejected():
    decision = check_order(caps(max_order_notional=500.0), order(), equity=100_000.0)
    assert decision.approved is False
    assert "notional" in decision.reasons


def test_a_side_outside_the_mandate_is_rejected():
    decision = check_order(caps(allowed_sides=("buy",)), order(side="sell"), equity=100_000.0)
    assert "side" in decision.reasons


def test_a_ticker_outside_the_universe_is_rejected():
    decision = check_order(caps(universe=("BBB",)), order(), equity=100_000.0)
    assert "universe" in decision.reasons


def test_the_daily_cap_is_cumulative():
    decision = check_order(
        caps(max_daily_notional=15_000.0), order(qty=60), equity=100_000.0, spent_today=10_000.0
    )
    assert "daily" in decision.reasons


def test_the_position_cap_uses_equity():
    decision = check_order(
        caps(max_position_pct=0.001, max_order_notional=10_000.0), order(), equity=100_000.0
    )
    assert "position" in decision.reasons


def test_a_zero_quantity_is_rejected():
    assert "qty" in check_order(caps(), order(qty=0), equity=100_000.0).reasons


def test_the_kill_switch_halt_resume_cycle(tmp_path, monkeypatch):
    monkeypatch.delenv("TRADE_KILL_SWITCH", raising=False)
    flag = tmp_path / "halt.flag"
    assert is_halted(str(flag)) is False

    assert halt("manual halt for testing", path=str(flag)) is True
    assert is_halted(str(flag)) is True
    assert "manual halt" in status(str(flag))["reason"]

    assert resume(str(flag)) is True
    assert is_halted(str(flag)) is False


def test_the_environment_flag_halts_without_a_file(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADE_KILL_SWITCH", "1")
    assert is_halted(str(tmp_path / "absent.flag")) is True
    monkeypatch.setenv("TRADE_KILL_SWITCH", "false")
    assert is_halted(str(tmp_path / "absent.flag")) is False
