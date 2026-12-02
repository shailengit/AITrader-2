"""Bounded LLM calls: step/token/time budgets and strict JSON handling.

The analyst desk runs several agents per request; without a hard budget a single
malformed ticker can burn a cloud quota. `complete_json` also refuses to return
partial JSON — a decision is never built on a guessed field.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from app.services.llm.budget import Budget, BudgetExceeded
from app.services.llm.json_client import JsonResponseError, complete_json


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def test_budget_allows_calls_under_the_limit():
    budget = Budget(max_steps=2, max_tokens=100, max_seconds=10)
    budget.record(steps=1, tokens=10)
    budget.check()  # 1 step used, 1 left


def test_budget_raises_when_steps_are_exhausted():
    budget = Budget(max_steps=1)
    budget.record(steps=1)
    with pytest.raises(BudgetExceeded) as exc:
        budget.check()
    assert exc.value.reason == "steps"


def test_budget_raises_when_tokens_are_exhausted():
    budget = Budget(max_steps=10, max_tokens=50)
    budget.record(tokens=50)
    with pytest.raises(BudgetExceeded) as exc:
        budget.check()
    assert exc.value.reason == "tokens"


def test_budget_raises_when_time_is_exhausted():
    clock = FakeClock()
    budget = Budget(max_seconds=30, clock=clock)
    budget.check()
    clock.advance(31)
    with pytest.raises(BudgetExceeded) as exc:
        budget.check()
    assert exc.value.reason == "seconds"


def _completer(*responses):
    calls = []

    def completer(messages):
        calls.append(messages)
        return responses[len(calls) - 1]

    return completer, calls


def test_complete_json_parses_a_fenced_block():
    completer, _ = _completer('```json\n{"action": "buy", "score": 71}\n```')
    out = complete_json("decide", completer=completer, purpose="desk", required_keys=["action"])
    assert out == {"action": "buy", "score": 71}


def test_complete_json_retries_once_on_malformed_output():
    completer, calls = _completer("not json at all", '{"action": "hold"}')
    out = complete_json(
        "decide", completer=completer, purpose="desk", required_keys=["action"]
    )
    assert out == {"action": "hold"}
    assert len(calls) == 2
    assert "JSON" in calls[1][-1]["content"]


def test_complete_json_raises_after_two_malformed_outputs():
    completer, _ = _completer("nope", "still nope")
    with pytest.raises(JsonResponseError):
        complete_json("decide", completer=completer, purpose="desk")


def test_complete_json_rejects_missing_required_keys():
    completer, _ = _completer('{"action": "buy"}', '{"action": "buy"}')
    with pytest.raises(JsonResponseError) as exc:
        complete_json(
            "decide", completer=completer, purpose="desk", required_keys=["action", "stop"]
        )
    assert "stop" in str(exc.value)


def test_complete_json_charges_the_budget():
    budget = Budget(max_steps=2, max_tokens=1000)
    completer, _ = _completer('{"a": 1}', '{"a": 1}', '{"a": 1}')
    complete_json("one", completer=completer, purpose="desk", budget=budget)
    complete_json("two", completer=completer, purpose="desk", budget=budget)
    with pytest.raises(BudgetExceeded):
        complete_json("three", completer=completer, purpose="desk", budget=budget)


def test_complete_json_validator_can_reject_semantics():
    def reject_negative(data):
        if data.get("score", 0) < 0:
            raise ValueError("score must be non-negative")
        return data

    completer, calls = _completer('{"score": -1}', '{"score": 5}')
    out = complete_json(
        "score it", completer=completer, purpose="desk", validator=reject_negative
    )
    assert out == {"score": 5}
    assert len(calls) == 2


def test_complete_json_reports_a_successful_call():
    records = []
    completer, _ = _completer('{"a": 1}')
    complete_json("x", completer=completer, purpose="desk", on_call=records.append)
    assert records[0]["purpose"] == "desk"
    assert records[0]["ok"] is True
    assert records[0]["tokens"] > 0


def test_complete_json_reports_a_failed_call():
    records = []
    completer, _ = _completer("nope", "still nope")
    with pytest.raises(JsonResponseError):
        complete_json("x", completer=completer, purpose="desk", on_call=records.append)
    assert records[-1]["ok"] is False
    assert records[-1]["error"]


def test_a_broken_usage_logger_does_not_break_the_call():
    def explode(_record):
        raise RuntimeError("logger down")

    completer, _ = _completer('{"a": 1}')
    assert complete_json(
        "x", completer=completer, purpose="desk", on_call=explode
    ) == {"a": 1}
