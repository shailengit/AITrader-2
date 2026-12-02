"""Decision dashboard guardrails, point-in-time memory, and settlement math."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from datetime import date

import pytest

from app.services.decisions.guardrails import GuardrailError, parse_decision
from app.services.decisions.memory import Lesson, filter_lessons
from app.services.decisions.settlement import evaluate_outcome


def payload(**overrides):
    base = {
        "ticker": "AAA",
        "as_of": "2026-11-30",
        "sentiment_score": 72,
        "trend_prediction": "bull",
        "operation_advice": "BUY",
        "decision_type": "BUY",
        "confidence": "HIGH",
        "guardrail_reason": "",
        "core_conclusion": "Momentum with a tight risk point.",
        "data_perspective": "Above MA50 on rising volume.",
        "intelligence": "No adverse filings.",
        "battle_plan": {
            "ideal_buy": 100.0,
            "secondary_buy": 99.0,
            "stop_loss": 96.0,
            "take_profit": 108.0,
        },
        "evidence_ids": ["e1"],
        "stale": False,
    }
    base.update(overrides)
    return base


def test_a_complete_buy_decision_passes():
    decision = parse_decision(payload())
    assert decision.decision_type == "BUY"
    assert decision.battle_plan.stop_loss == pytest.approx(96.0)
    assert decision.guardrail_reason == ""


def test_a_missing_required_field_is_rejected():
    bad = payload()
    bad.pop("core_conclusion")
    with pytest.raises(GuardrailError) as exc:
        parse_decision(bad)
    assert "core_conclusion" in str(exc.value)


def test_a_buy_without_a_stop_is_rejected():
    bad = payload()
    bad["battle_plan"] = {"ideal_buy": 100.0, "secondary_buy": 99.0}
    with pytest.raises(GuardrailError) as exc:
        parse_decision(bad)
    assert "stop_loss" in str(exc.value)


def test_a_score_outside_the_band_overrides_the_action_and_explains_why():
    decision = parse_decision(payload(sentiment_score=15, decision_type="BUY"))
    assert decision.decision_type == "SELL"
    assert "sentiment" in decision.guardrail_reason.lower()


def test_a_stale_decision_is_capped_to_low_confidence():
    decision = parse_decision(payload(stale=True, confidence="HIGH"))
    assert decision.confidence == "LOW"
    assert "stale" in decision.guardrail_reason.lower()


def test_an_out_of_range_score_is_rejected():
    with pytest.raises(GuardrailError):
        parse_decision(payload(sentiment_score=140))


def test_a_non_positive_stop_is_rejected():
    bad = payload()
    bad["battle_plan"]["stop_loss"] = 0
    with pytest.raises(GuardrailError):
        parse_decision(bad)


# ---------------------------------------------------------------------------
# Point-in-time memory
# ---------------------------------------------------------------------------

def lesson(ticker, as_of, text):
    return Lesson(ticker=ticker, lesson_text=text, as_of_date=as_of)


def test_memory_excludes_lessons_from_the_same_day_and_the_future():
    lessons = [
        lesson("AAA", "2026-11-30", "same day"),
        lesson("AAA", "2026-12-15", "future"),
        lesson("AAA", "2026-11-01", "older same ticker"),
        lesson("BBB", "2026-11-10", "older cross ticker"),
    ]
    same, cross = filter_lessons(lessons, ticker="AAA", as_of="2026-11-30")
    assert [item.lesson_text for item in same] == ["older same ticker"]
    assert [item.lesson_text for item in cross] == ["older cross ticker"]


def test_memory_caps_same_ticker_and_cross_ticker_lessons():
    lessons = [lesson("AAA", f"2026-11-{i:02d}", f"aaa-{i}") for i in range(1, 10)]
    lessons += [lesson("BBB", f"2026-11-{i:02d}", f"bbb-{i}") for i in range(1, 10)]
    same, cross = filter_lessons(lessons, ticker="AAA", as_of="2026-12-01", same_ticker=3, cross_ticker=2)
    assert len(same) == 3
    assert len(cross) == 2


# ---------------------------------------------------------------------------
# Settlement
# ---------------------------------------------------------------------------

def test_a_long_that_rose_hits_and_beats_the_benchmark():
    out = evaluate_outcome(
        entry=100.0, exit_price=105.0, bench_entry=400.0, bench_exit=404.0,
        decision_type="BUY",
    )
    assert out["decision_return"] == pytest.approx(0.05)
    assert out["benchmark_return"] == pytest.approx(0.01)
    assert out["alpha"] == pytest.approx(0.04)
    assert out["hit"] is True


def test_a_long_that_fell_misses():
    out = evaluate_outcome(
        entry=100.0, exit_price=98.0, bench_entry=400.0, bench_exit=402.0,
        decision_type="BUY",
    )
    assert out["hit"] is False


def test_a_sell_call_is_right_when_price_falls():
    out = evaluate_outcome(
        entry=100.0, exit_price=95.0, bench_entry=400.0, bench_exit=402.0,
        decision_type="SELL",
    )
    assert out["hit"] is True


def test_zero_prices_are_rejected():
    with pytest.raises(ValueError):
        evaluate_outcome(entry=0, exit_price=100, bench_entry=1, bench_exit=1, decision_type="BUY")


def test_returns_are_formatted_with_a_direction_word_not_a_sign():
    from app.services.decisions.service import format_return

    assert format_return(-0.0665) == "down 6.65%"
    assert format_return(0.0272) == "up 2.72%"


def test_decision_types_map_to_allowed_journal_signal_types():
    from app.services.decisions.service import journal_signal_type

    assert journal_signal_type("BUY") == "buy"
    assert journal_signal_type("SELL") == "sell"
    assert journal_signal_type("HOLD") == "hold"
    assert journal_signal_type("WATCH") == "hold"
    assert journal_signal_type("SOMETHING_ELSE") == "hold"
