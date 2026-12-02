"""Bounded analyst desk: specialists, one debate, a memo, and a guarded decision.

Every model call goes through `complete_json`, so a run is bounded by steps,
tokens and wall-clock time, and no call can return a partial dashboard. Figures
in the memo or dashboard must appear in the evidence bundle.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from app.services.decisions.evidence import EvidenceBundle, figures_grounded
from app.services.decisions.guardrails import GuardrailError, parse_decision
from app.services.decisions.schema import DecisionDashboard
from app.services.llm.budget import Budget
from app.services.llm.json_client import complete_json

ANALYSTS = ("equity", "macro", "quant", "risk")


@dataclass(frozen=True)
class DeskReport:
    agent: str
    content: str
    evidence_ids: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class DeskResult:
    ticker: str
    as_of: str
    reports: List[DeskReport]
    memo: str
    dashboard: DecisionDashboard
    grounded: bool
    budget: Dict[str, object] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, object]:
        return {
            "ticker": self.ticker,
            "as_of": self.as_of,
            "reports": [asdict(report) for report in self.reports],
            "memo": self.memo,
            "dashboard": self.dashboard.model_dump(mode="json"),
            "grounded": self.grounded,
            "budget": self.budget,
        }


class AnalystDesk:
    def __init__(
        self,
        completer: Callable,
        *,
        rounds: int = 1,
        budget: Optional[Budget] = None,
        model: str = "",
        on_call: Optional[Callable[[dict], None]] = None,
    ) -> None:
        self.completer = completer
        self.rounds = max(0, int(rounds))
        self.budget = budget or Budget(max_steps=12, max_tokens=200_000, max_seconds=240)
        self.model = model
        self.on_call = on_call

    def _ask(
        self,
        role: str,
        prompt: str,
        required_keys: Sequence[str],
    ) -> dict:
        return complete_json(
            prompt,
            completer=self.completer,
            purpose=f"desk:{role}",
            required_keys=required_keys,
            budget=self.budget,
            model=self.model,
            on_call=self.on_call,
        )

    def run(
        self,
        *,
        ticker: str,
        as_of: str,
        evidence: EvidenceBundle,
        context: Dict[str, object],
    ) -> DeskResult:
        items = list(evidence)
        base = (
            f"TICKER: {ticker}\nAS OF: {as_of}\n\n"
            f"EVIDENCE:\n{evidence.render()}\n\n"
            f"CONTEXT:\n{json.dumps(context, default=str)[:4000]}\n\n"
            "Every number you state must come from the evidence. "
            "Respond with a single JSON object and nothing else."
        )

        reports: List[DeskReport] = []
        for role in ANALYSTS:
            data = self._ask(
                role,
                f"{base}\n\nROLE: {role}\nWrite a concise analyst report.\n"
                'Respond as JSON with exactly these keys: '
                '{"summary": "<2-4 sentences>", "evidence_ids": ["e1"]}.',
                ["summary"],
            )
            reports.append(
                DeskReport(
                    agent=role,
                    content=str(data["summary"]),
                    evidence_ids=[str(item) for item in (data.get("evidence_ids") or [])],
                )
            )

        transcript = "\n".join(f"{report.agent}: {report.content}" for report in reports)
        bull_argument = ""
        for _ in range(self.rounds):
            bull = self._ask(
                "bull",
                f"{base}\n\nROLE: bull\nREPORTS:\n{transcript}\n"
                f"PRIOR BULL CASE:\n{bull_argument}\nArgue the constructive case.\n"
                'Respond as JSON: {"argument": "<3-5 sentences>"}.',
                ["argument"],
            )
            bull_argument = str(bull["argument"])
            reports.append(DeskReport(agent="bull", content=bull_argument))

            bear = self._ask(
                "bear",
                f"{base}\n\nROLE: bear\nREPORTS:\n{transcript}\n"
                f"BULL CASE:\n{bull_argument}\nArgue the risks.\n"
                'Respond as JSON: {"argument": "<3-5 sentences>"}.',
                ["argument"],
            )
            reports.append(DeskReport(agent="bear", content=str(bear["argument"])))

        memo_data = self._ask(
            "manager",
            f"{base}\n\nROLE: manager\nDEBATE:\n"
            + "\n".join(f"{report.agent}: {report.content}" for report in reports)
            + "\nWrite the investment memo.\n"
            'Respond as JSON: {"memo": "<150-250 word memo>"}.',
            ["memo"],
        )
        memo = str(memo_data["memo"])

        trader = self._ask(
            "trader",
            f"{base}\n\nROLE: trader\nMEMO:\n{memo}\n"
            "Return the decision dashboard as JSON.\n"
            'Respond as JSON with exactly this shape: {"dashboard": {'
            '"sentiment_score": <integer 0-100>, '
            '"trend_prediction": "strong_bull|bull|neutral|bear|strong_bear", '
            '"operation_advice": "<short phrase>", '
            '"decision_type": "BUY|HOLD|WATCH|SELL", '
            '"confidence": "HIGH|MEDIUM|LOW", "guardrail_reason": "", '
            '"core_conclusion": "<one sentence>", "data_perspective": "<one sentence>", '
            '"intelligence": "<one sentence>", '
            '"battle_plan": {"ideal_buy": <number|null>, "secondary_buy": <number|null>, '
            '"stop_loss": <number|null>, "take_profit": <number|null>}, '
            '"evidence_ids": ["e1"], "stale": false}}. '
            "A BUY requires a numeric stop_loss. sentiment_score >= 60 maps to BUY, "
            "40-59 to HOLD, 20-39 to WATCH, below 20 to SELL.",
            ["dashboard"],
        )
        payload = dict(trader["dashboard"])
        payload["ticker"] = ticker.upper()
        payload["as_of"] = as_of
        dashboard = parse_decision(payload)

        texts = [
            memo,
            dashboard.core_conclusion,
            dashboard.data_perspective,
            dashboard.intelligence,
            dashboard.operation_advice,
            dashboard.guardrail_reason,
        ]
        grounded, unmatched = figures_grounded("\n".join(texts), items)
        if not grounded:
            raise GuardrailError(f"ungrounded figures: {', '.join(unmatched)}")

        return DeskResult(
            ticker=ticker.upper(),
            as_of=as_of,
            reports=reports,
            memo=memo,
            dashboard=dashboard,
            grounded=True,
            budget=self.budget.as_dict(),
        )
