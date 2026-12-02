"""Decision guardrails: required fields, score bands, and stale-data caps.

A decision is never silently repaired into something the model did not say. An
override is allowed only where the rule is mechanical (score band), and it is
recorded in `guardrail_reason`. Missing risk data fails closed.
"""
from __future__ import annotations

from typing import Dict

from app.services.decisions.schema import DecisionDashboard


class GuardrailError(ValueError):
    """The payload cannot be turned into a trustworthy decision."""


REQUIRED_FIELDS = (
    "ticker",
    "as_of",
    "sentiment_score",
    "trend_prediction",
    "operation_advice",
    "decision_type",
    "confidence",
    "core_conclusion",
    "battle_plan",
)

# (minimum score, action) — highest band that the score reaches.
_BANDS = ((80, "BUY"), (60, "BUY"), (40, "HOLD"), (20, "WATCH"), (0, "SELL"))


def band_action(score: int) -> str:
    for threshold, action in _BANDS:
        if score >= threshold:
            return action
    return "SELL"


def parse_decision(payload: Dict) -> DecisionDashboard:
    missing = [
        field
        for field in REQUIRED_FIELDS
        if field not in payload or payload[field] is None or payload[field] == ""
    ]
    if missing:
        raise GuardrailError(f"missing required fields: {', '.join(missing)}")

    score = payload.get("sentiment_score")
    if not isinstance(score, (int, float)) or not 0 <= score <= 100:
        raise GuardrailError("sentiment_score must be a number between 0 and 100")

    plan = dict(payload.get("battle_plan") or {})
    decision_type = str(payload["decision_type"]).upper()
    confidence = str(payload.get("confidence", "MEDIUM")).upper()
    stale = bool(payload.get("stale"))
    reasons = []

    expected = band_action(int(score))
    if decision_type != expected:
        reasons.append(f"sentiment {int(score)} implies {expected}, not {decision_type}")
        decision_type = expected

    if decision_type == "BUY":
        stop = plan.get("stop_loss")
        if stop is None:
            raise GuardrailError("a BUY decision requires battle_plan.stop_loss")
        try:
            stop = float(stop)
        except (TypeError, ValueError) as exc:
            raise GuardrailError("stop_loss must be numeric") from exc
        if stop <= 0:
            raise GuardrailError("stop_loss must be positive")
        plan["stop_loss"] = stop

    if stale and confidence != "LOW":
        reasons.append("stale data caps confidence at LOW")
        confidence = "LOW"

    existing = (payload.get("guardrail_reason") or "").strip()
    joined = "; ".join(filter(None, [existing, *reasons]))

    try:
        return DecisionDashboard(
            **{
                **payload,
                "decision_type": decision_type,
                "confidence": confidence,
                "battle_plan": plan,
                "guardrail_reason": joined,
            }
        )
    except Exception as exc:  # pydantic validation
        raise GuardrailError(str(exc)) from exc
