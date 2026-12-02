"""Bounded analyst desk: reports, one debate round, memo, guarded dashboard."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from app.services.decisions.evidence import EvidenceBundle, EvidenceItem
from app.services.decisions.guardrails import GuardrailError
from app.services.llm.budget import Budget, BudgetExceeded
from app.services.agents_desk.orchestrator import AnalystDesk


DASHBOARD = {
    "sentiment_score": 72,
    "trend_prediction": "bull",
    "operation_advice": "BUY",
    "decision_type": "BUY",
    "confidence": "HIGH",
    "guardrail_reason": "",
    "core_conclusion": "Revenue grew 23% and price is above MA50.",
    "data_perspective": "Above MA50.",
    "intelligence": "No adverse filings.",
    "battle_plan": {"ideal_buy": 100.0, "stop_loss": 96.0, "take_profit": 108.0},
    "evidence_ids": ["e1"],
    "stale": False,
}


class ScriptedCompleter:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, messages):
        prompt = messages[-1]["content"]
        role = "unknown"
        for candidate in ("equity", "macro", "quant", "risk", "bull", "bear",
                          "manager", "trader"):
            if f"ROLE: {candidate}" in prompt:
                role = candidate
                break
        self.calls.append(role)
        return json.dumps(self.responses[role])


def evidence():
    bundle = EvidenceBundle()
    bundle.add(EvidenceItem(
        source_type="web",
        source_uri="https://example.com/report",
        title="Q3 revenue grew 23%",
        snippet="Revenue grew 23% to $1.2B.",
    ))
    return bundle


def responses(dashboard=None, memo="Revenue grew 23%; trend intact."):
    return {
        "equity": {"summary": "Revenue grew 23%.", "evidence_ids": ["e1"]},
        "macro": {"summary": "Rates stable.", "evidence_ids": []},
        "quant": {"summary": "Above MA50.", "evidence_ids": ["e1"]},
        "risk": {"summary": "Stop at 96.", "evidence_ids": ["e1"]},
        "bull": {"argument": "Revenue grew 23%."},
        "bear": {"argument": "Valuation is rich."},
        "manager": {"memo": memo},
        "trader": {"dashboard": dashboard or DASHBOARD},
    }


def test_run_emits_reports_a_memo_and_a_guarded_dashboard():
    desk = AnalystDesk(ScriptedCompleter(responses()))
    result = desk.run(ticker="AAA", as_of="2026-11-30", evidence=evidence(), context={})

    assert [report.agent for report in result.reports[:4]] == ["equity", "macro", "quant", "risk"]
    assert "Revenue grew 23%" in result.memo
    assert result.dashboard.decision_type == "BUY"
    assert result.grounded is True


def test_the_debate_is_bounded_to_the_configured_rounds():
    one = ScriptedCompleter(responses())
    AnalystDesk(one, rounds=1).run(ticker="AAA", as_of="2026-11-30", evidence=evidence(), context={})
    assert one.calls.count("bull") == 1
    assert one.calls.count("bear") == 1

    two = ScriptedCompleter(responses())
    AnalystDesk(two, rounds=2).run(ticker="AAA", as_of="2026-11-30", evidence=evidence(), context={})
    assert two.calls.count("bull") == 2
    assert two.calls.count("bear") == 2


def test_an_ungrounded_figure_in_the_memo_is_rejected():
    bad = responses(memo="Revenue grew 23% and upside is 42%.")
    desk = AnalystDesk(ScriptedCompleter(bad))
    with pytest.raises(GuardrailError) as exc:
        desk.run(ticker="AAA", as_of="2026-11-30", evidence=evidence(), context={})
    assert "42" in str(exc.value)


def test_an_ungrounded_figure_in_the_dashboard_is_rejected():
    dashboard = dict(DASHBOARD, core_conclusion="Upside is 57% from here.")
    desk = AnalystDesk(ScriptedCompleter(responses(dashboard=dashboard)))
    with pytest.raises(GuardrailError):
        desk.run(ticker="AAA", as_of="2026-11-30", evidence=evidence(), context={})


def test_the_budget_aborts_a_long_run():
    desk = AnalystDesk(
        ScriptedCompleter(responses()),
        budget=Budget(max_steps=3, max_tokens=100_000, max_seconds=60),
    )
    with pytest.raises(BudgetExceeded):
        desk.run(ticker="AAA", as_of="2026-11-30", evidence=evidence(), context={})


def test_a_buy_without_a_stop_is_rejected_by_the_guardrail():
    dashboard = dict(DASHBOARD, battle_plan={"ideal_buy": 100.0})
    desk = AnalystDesk(ScriptedCompleter(responses(dashboard=dashboard)))
    with pytest.raises(GuardrailError):
        desk.run(ticker="AAA", as_of="2026-11-30", evidence=evidence(), context={})
