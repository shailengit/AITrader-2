"""Deterministic pre-trade risk gate and capped fixed-fractional sizing."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from app.services.intraday.risk_gate import (
    AccountState,
    GateDecision,
    RiskConfig,
    Ticket,
    evaluate_ticket,
)
from app.services.intraday.sizing import size_ticket


def ticket(**overrides):
    base = dict(
        ticker="AAA", side="long", qty=100, entry=10.0, stop=9.8, target=10.4,
        stop_attached=True,
    )
    base.update(overrides)
    return Ticket(**base)


def state(**overrides):
    base = dict(equity=100_000.0, cash=50_000.0)
    base.update(overrides)
    return AccountState(**base)


def test_a_clean_long_is_approved_and_every_check_is_reported():
    decision = evaluate_ticket(ticket(), state(), RiskConfig(), now="10:15")
    assert decision.approved is True
    assert decision.reasons == []
    assert "risk_per_trade" in decision.checks
    assert "entry_window" in decision.checks


def test_loss_at_stop_above_the_cap_is_blocked():
    decision = evaluate_ticket(
        ticket(qty=1000), state(), RiskConfig(max_loss_per_trade_usd=50), now="10:15"
    )
    assert decision.approved is False
    assert "risk_per_trade" in decision.reasons


def test_a_missing_stop_is_blocked():
    decision = evaluate_ticket(
        ticket(stop_attached=False), state(), RiskConfig(), now="10:15"
    )
    assert decision.approved is False
    assert "stop_attached" in decision.reasons


def test_a_stop_at_or_above_entry_is_blocked():
    decision = evaluate_ticket(ticket(stop=10.0), state(), RiskConfig(), now="10:15")
    assert "stop_below_entry" in decision.reasons


def test_a_duplicate_open_ticker_is_blocked():
    decision = evaluate_ticket(
        ticket(), state(open_tickers=("AAA",)), RiskConfig(), now="10:15"
    )
    assert "duplicate" in decision.reasons


def test_an_entry_outside_the_window_is_blocked():
    assert "entry_window" in evaluate_ticket(
        ticket(), state(), RiskConfig(), now="09:30"
    ).reasons
    assert "entry_window" in evaluate_ticket(
        ticket(), state(), RiskConfig(), now="15:45"
    ).reasons


def test_the_daily_loss_limit_blocks_further_entries():
    decision = evaluate_ticket(
        ticket(), state(realized_pnl_today=-150.0), RiskConfig(), now="10:15"
    )
    assert "daily_loss" in decision.reasons


def test_the_daily_trade_count_blocks_further_entries():
    decision = evaluate_ticket(
        ticket(), state(trades_today=3), RiskConfig(), now="10:15"
    )
    assert "trade_count" in decision.reasons


def test_reward_to_risk_below_the_minimum_is_blocked():
    decision = evaluate_ticket(
        ticket(target=10.1), state(), RiskConfig(min_reward_risk=1.0), now="10:15"
    )
    assert "reward_risk" in decision.reasons


def test_shorts_are_blocked_unless_enabled():
    assert "side" in evaluate_ticket(
        ticket(side="short"), state(), RiskConfig(), now="10:15"
    ).reasons


def test_pdt_guard_blocks_a_small_account_with_three_day_trades():
    decision = evaluate_ticket(
        ticket(), state(equity=10_000.0, day_trades_5d=3), RiskConfig(), now="10:15"
    )
    assert "pdt" in decision.reasons


def test_pdt_guard_allows_a_larger_account():
    decision = evaluate_ticket(
        ticket(), state(equity=50_000.0, day_trades_5d=5), RiskConfig(), now="10:15"
    )
    assert "pdt" not in decision.reasons


def test_cash_buffer_blocks_an_order_that_leaves_too_little_cash():
    decision = evaluate_ticket(
        ticket(qty=4000, stop=9.9, target=10.2), state(cash=40_000.0),
        RiskConfig(max_loss_per_trade_usd=100_000), now="10:15",
    )
    assert "cash_buffer" in decision.reasons


def test_sizing_is_capped_by_the_risk_budget():
    size = size_ticket(
        equity=100_000.0, cash=100_000.0, entry=10.0, stop=9.8,
        max_loss_usd=100.0, max_position_pct=1.0, max_order_usd=1_000_000,
        cash_buffer_pct=0.0,
    )
    assert size.shares == 500  # $100 / $0.20 risk per share
    assert size.capped_by == "risk"


def test_sizing_is_capped_by_position_size():
    size = size_ticket(
        equity=10_000.0, cash=10_000.0, entry=10.0, stop=9.0,
        max_loss_usd=10_000.0, max_position_pct=0.10, max_order_usd=1_000_000,
        cash_buffer_pct=0.0,
    )
    assert size.shares == 100  # 10% of $10k at $10
    assert size.capped_by == "position"


def test_sizing_is_capped_by_the_cash_buffer():
    size = size_ticket(
        equity=10_000.0, cash=2_000.0, entry=10.0, stop=9.0,
        max_loss_usd=10_000.0, max_position_pct=1.0, max_order_usd=1_000_000,
        cash_buffer_pct=0.10,
    )
    assert size.shares == 100  # $2,000 - $1,000 buffer = $1,000
    assert size.capped_by == "cash"


def test_sizing_returns_zero_shares_when_risk_per_share_is_too_large():
    size = size_ticket(
        equity=100_000.0, cash=100_000.0, entry=100.0, stop=99.0,
        max_loss_usd=0.5, max_position_pct=1.0, max_order_usd=1_000_000,
        cash_buffer_pct=0.0,
    )
    assert size.shares == 0
    assert size.capped_by == "none"
