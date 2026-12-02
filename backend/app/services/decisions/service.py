"""Run the analyst desk for one ticker and persist its decision."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import date, timedelta
from typing import Dict, Optional

from app.services import market_calendar
from app.services.agents_desk.orchestrator import AnalystDesk
from app.services.data_service import DataService
from app.services.decisions.evidence import EvidenceBundle, EvidenceItem
from app.services.decisions.memory import retrieve_lessons
from app.services.llm import Budget, db_usage_log, local_completer
from app.services.markov import posture_service

logger = logging.getLogger(__name__)


JOURNAL_SIGNAL_TYPES = {"BUY": "buy", "SELL": "sell", "HOLD": "hold", "WATCH": "hold"}


def journal_signal_type(decision_type: str) -> str:
    """journal_signal.signal_type is constrained to entry|exit|buy|sell|hold."""
    return JOURNAL_SIGNAL_TYPES.get(str(decision_type).upper(), "hold")


def format_return(value: float) -> str:
    """Unsigned magnitude plus a direction word.

    A signed `-6.65%` in the evidence is routinely written as `6.65%` (direction
    in prose) by the model, which the grounding check would reject as invented.
    """
    direction = "up" if value >= 0 else "down"
    return f"{direction} {abs(value) * 100:.2f}%"


def _bars_evidence(bundle: EvidenceBundle, ticker: str, as_of: str) -> Optional[float]:
    start = (date.fromisoformat(as_of) - timedelta(days=400)).isoformat()
    try:
        bars = DataService.get_ohlcv_data(ticker, start, as_of, frequency="daily")
    except Exception as exc:
        logger.warning("desk bars failed for %s: %s", ticker, exc)
        return None
    if bars is None or len(bars) < 50:
        return None
    close = bars["Close"].astype(float)
    last = float(close.iloc[-1])
    ma50 = float(close.tail(50).mean())
    ret20 = last / float(close.iloc[-21]) - 1.0 if len(close) > 20 else 0.0
    bundle.add(EvidenceItem(
        source_type="bars",
        source_uri=f"sp1500_1d:{ticker}",
        title=f"{ticker} last close {last:.2f}",
        snippet=(
            f"20-session return {format_return(ret20)}; MA50 {ma50:.2f}; "
            f"last {'above' if last > ma50 else 'below'} MA50."
        ),
        as_of_date=date.fromisoformat(as_of),
    ))
    return ret20


def _fundamentals_evidence(bundle: EvidenceBundle, ticker: str, as_of: str) -> None:
    from app.services.screening.packs.runner import _financials

    fin = _financials(ticker, as_of)
    if not fin.get("period_end"):
        return
    growth = fin.get("eps_growth_yoy")
    text = (
        f"EPS growth {growth:.2f}% year over year"
        if growth is not None
        else "EPS growth unavailable"
    )
    bundle.add(EvidenceItem(
        source_type="fundamentals",
        source_uri=f"stock_financials_quarterly:{ticker}",
        title=f"{ticker} reported {fin['period_end']}",
        snippet=text,
        as_of_date=date.fromisoformat(as_of),
    ))


def _posture_evidence(bundle: EvidenceBundle) -> None:
    posture = posture_service.latest_snapshot()
    if not posture:
        return
    bundle.add(EvidenceItem(
        source_type="posture",
        source_uri="market_posture_daily:latest",
        title=f"Market breadth {float(posture['breadth_score']):.2f}",
        snippet=(
            f"Distribution {posture['distribution_status']}; "
            f"top risk {float(posture['top_risk']):.2f}; "
            f"uptrend ratio {float(posture['uptrend_ratio']):.2f}%."
        ),
    ))


def _memory_evidence(bundle: EvidenceBundle, ticker: str, as_of: str) -> None:
    same, cross = retrieve_lessons(ticker, as_of)
    for lesson in list(same) + list(cross):
        bundle.add(EvidenceItem(
            source_type="memory",
            source_uri=f"memory_lesson:{lesson.source_decision_id or 'unknown'}",
            title=f"Lesson for {lesson.ticker} ({lesson.as_of_date})",
            snippet=lesson.lesson_text,
            as_of_date=date.fromisoformat(lesson.as_of_date)
            if isinstance(lesson.as_of_date, str) else lesson.as_of_date,
        ))


def build_evidence(ticker: str, as_of: str) -> EvidenceBundle:
    bundle = EvidenceBundle()
    ret20 = _bars_evidence(bundle, ticker, as_of)
    _fundamentals_evidence(bundle, ticker, as_of)
    _posture_evidence(bundle)
    _memory_evidence(bundle, ticker, as_of)
    return bundle


def run_desk(
    ticker: str,
    *,
    as_of: Optional[str] = None,
    rounds: int = 1,
) -> Dict[str, object]:
    as_of = as_of or date.today().isoformat()
    ticker = ticker.upper()
    if not market_calendar.is_trading_day(date.fromisoformat(as_of)):
        logger.info("%s is not a trading day; the desk still runs on the last close", as_of)

    evidence = build_evidence(ticker, as_of)
    if len(evidence) == 0:
        return {"ticker": ticker, "as_of": as_of, "error": "no evidence available"}

    posture = posture_service.latest_snapshot() or {}
    context = {"posture": posture, "as_of": as_of}
    desk = AnalystDesk(
        local_completer(max_tokens=1800),
        rounds=rounds,
        budget=Budget(max_steps=12, max_tokens=200_000, max_seconds=240),
        on_call=db_usage_log,
    )
    result = desk.run(ticker=ticker, as_of=as_of, evidence=evidence, context=context)
    payload = result.as_dict()
    payload["run_id"] = persist_desk(result, evidence_ids=evidence.ids)
    payload["stored"] = payload["run_id"] is not None
    return payload


def persist_desk(result, *, evidence_ids) -> Optional[str]:
    """Persist the run, its messages, the proposal, and a decision_record."""
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        with SessionLocal() as session:
            budget = result.budget or {}
            run_id = session.execute(
                text(
                    "INSERT INTO desk_run "
                    "(ticker, as_of_date, mode, budget, steps_used, tokens_used, "
                    " elapsed_ms, status, grounding_status) "
                    "VALUES (:ticker, :as_of, 'desk', CAST(:budget AS jsonb), :steps, :tokens, "
                    "        :elapsed_ms, 'completed', 'grounded') RETURNING id::text"
                ),
                {
                    "ticker": result.ticker,
                    "as_of": result.as_of,
                    "budget": json.dumps(budget),
                    "steps": int(budget.get("steps", 0)),
                    "tokens": int(budget.get("tokens", 0)),
                    "elapsed_ms": int(float(budget.get("elapsed", 0)) * 1000),
                },
            ).scalar()

            for report in result.reports:
                session.execute(
                    text(
                        "INSERT INTO desk_message "
                        "(run_id, role, agent, content, citations) "
                        "VALUES (CAST(:run_id AS uuid), 'assistant', :agent, :content, "
                        "        CAST(:citations AS jsonb))"
                    ),
                    {
                        "run_id": run_id,
                        "agent": report.agent,
                        "content": report.content,
                        "citations": json.dumps(report.evidence_ids),
                    },
                )

            session.execute(
                text(
                    "INSERT INTO desk_message (run_id, role, agent, content, citations) "
                    "VALUES (CAST(:run_id AS uuid), 'assistant', 'manager', :content, '[]'::jsonb)"
                ),
                {"run_id": run_id, "content": result.memo},
            )

            dashboard = result.dashboard
            plan = dashboard.battle_plan
            session.execute(
                text(
                    "INSERT INTO desk_proposal "
                    "(run_id, decision_type, confidence, action, entry, stop, target, "
                    " guardrail_reason, thesis, evidence_ids) "
                    "VALUES (CAST(:run_id AS uuid), :decision_type, :confidence, :action, "
                    "        :entry, :stop, :target, :guardrail_reason, :thesis, "
                    "        CAST(:evidence_ids AS jsonb))"
                ),
                {
                    "run_id": run_id,
                    "decision_type": dashboard.decision_type.value,
                    "confidence": dashboard.confidence.value,
                    "action": dashboard.operation_advice,
                    "entry": plan.ideal_buy,
                    "stop": plan.stop_loss,
                    "target": plan.take_profit,
                    "guardrail_reason": dashboard.guardrail_reason,
                    "thesis": dashboard.core_conclusion,
                    "evidence_ids": json.dumps([str(item) for item in evidence_ids]),
                },
            )

            decision_id = session.execute(
                text(
                    "INSERT INTO decision_record "
                    "(run_id, ticker, as_of_date, sentiment_score, trend_prediction, "
                    " operation_advice, decision_type, confidence, guardrail_reason, "
                    " core_conclusion, data_perspective, intelligence, battle_plan, stale) "
                    "VALUES (CAST(:run_id AS uuid), :ticker, :as_of, :sentiment, :trend, "
                    "        :advice, :decision_type, :confidence, :guardrail_reason, "
                    "        :core, :data, :intel, CAST(:battle_plan AS jsonb), :stale) "
                    "RETURNING id::text"
                ),
                {
                    "run_id": run_id,
                    "ticker": dashboard.ticker,
                    "as_of": dashboard.as_of.isoformat(),
                    "sentiment": dashboard.sentiment_score,
                    "trend": dashboard.trend_prediction.value,
                    "advice": dashboard.operation_advice,
                    "decision_type": dashboard.decision_type.value,
                    "confidence": dashboard.confidence.value,
                    "guardrail_reason": dashboard.guardrail_reason,
                    "core": dashboard.core_conclusion,
                    "data": dashboard.data_perspective,
                    "intel": dashboard.intelligence,
                    "battle_plan": dashboard.battle_plan.model_dump_json(),
                    "stale": dashboard.stale,
                },
            ).scalar()
            session.commit()

        _write_journal_signal(result, decision_id)
        return run_id
    except Exception as exc:
        logger.warning("desk persistence failed: %s", exc)
        return None


def _write_journal_signal(result, decision_id: Optional[str]) -> None:
    from datetime import datetime

    from app.services.coach import journal

    try:
        # journal_strategy.kind is constrained to screener|quantgen|markov|manual.
        strategy = journal.upsert_strategy(
            kind="manual", name="analyst_desk", notes="Analyst desk decisions"
        )
        if strategy is None:
            return
        run = journal.record_strategy_run(
            strategy.id,
            started_at=datetime.utcnow(),
            result_summary={"ticker": result.ticker, "decision_id": decision_id},
            as_of_date=result.dashboard.as_of,
        )
        if run is None:
            return
        journal.record_signal(
            run.id,
            ticker=result.ticker,
            signal_type=journal_signal_type(result.dashboard.decision_type.value),
            as_of_date=result.dashboard.as_of,
            signal_strength=float(result.dashboard.sentiment_score),
            payload={
                "decision_id": decision_id,
                "confidence": result.dashboard.confidence.value,
                "stop_loss": result.dashboard.battle_plan.stop_loss,
                "take_profit": result.dashboard.battle_plan.take_profit,
            },
        )
    except Exception as exc:
        logger.warning("desk journal signal failed: %s", exc)
