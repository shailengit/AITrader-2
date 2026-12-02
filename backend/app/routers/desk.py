"""Analyst desk, decision, and memory endpoints."""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.decisions.memory import list_lessons
from app.services.decisions.service import run_desk
from app.services.decisions.settlement import settle_decision

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Analyst Desk"])


class DeskRunRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=10)
    as_of: Optional[date] = None
    rounds: int = Field(default=1, ge=0, le=3)


@router.post("/desk/run")
def desk_run(request: DeskRunRequest) -> dict:
    return run_desk(
        request.ticker.upper(),
        as_of=(request.as_of or date.today()).isoformat(),
        rounds=request.rounds,
    )


@router.get("/desk/runs/{run_id}")
def desk_run_detail(run_id: str) -> dict:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            run = conn.execute(
                text(
                    "SELECT id::text, ticker, as_of_date::text, status, grounding_status, "
                    "steps_used, tokens_used, elapsed_ms, created_at "
                    "FROM desk_run WHERE id::text = :rid"
                ),
                {"rid": run_id},
            ).mappings().first()
            if run is None:
                raise HTTPException(status_code=404, detail="desk run not found")
            messages = conn.execute(
                text(
                    "SELECT agent, role, content, citations, created_at "
                    "FROM desk_message WHERE run_id::text = :rid ORDER BY created_at"
                ),
                {"rid": run_id},
            ).mappings().all()
            proposal = conn.execute(
                text(
                    "SELECT decision_type, confidence, action, entry, stop, target, "
                    "guardrail_reason, thesis, evidence_ids "
                    "FROM desk_proposal WHERE run_id::text = :rid"
                ),
                {"rid": run_id},
            ).mappings().first()
        return {
            "run": dict(run),
            "messages": [dict(row) for row in messages],
            "proposal": dict(proposal) if proposal else None,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("desk run read failed: %s", exc)
        raise HTTPException(status_code=503, detail="desk store unavailable") from exc


@router.get("/decisions")
def decisions(limit: int = Query(default=100, ge=1, le=500), ticker: Optional[str] = None) -> dict:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        params = {"limit": limit}
        clause = ""
        if ticker:
            clause = "WHERE d.ticker = :ticker"
            params["ticker"] = ticker.upper()
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT d.id::text, d.ticker, d.as_of_date::text, d.sentiment_score, "
                    "d.trend_prediction, d.operation_advice, d.decision_type, d.confidence, "
                    "d.guardrail_reason, d.stale, o.hit, o.alpha "
                    "FROM decision_record d LEFT JOIN decision_outcome o ON o.decision_id = d.id "
                    f"{clause} ORDER BY d.created_at DESC LIMIT :limit"
                ),
                params,
            ).mappings().all()
        return {"decisions": [dict(row) for row in rows]}
    except Exception as exc:
        logger.warning("decision listing failed: %s", exc)
        return {"decisions": [], "degraded": True}


@router.get("/decisions/{decision_id}")
def decision_detail(decision_id: str) -> dict:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT d.*, d.id::text, d.as_of_date::text, o.hit, o.alpha, "
                    "o.decision_return, o.benchmark_return, o.settle_date::text "
                    "FROM decision_record d LEFT JOIN decision_outcome o ON o.decision_id = d.id "
                    "WHERE d.id::text = :did"
                ),
                {"did": decision_id},
            ).mappings().first()
    except Exception as exc:
        logger.warning("decision detail failed: %s", exc)
        raise HTTPException(status_code=503, detail="decision store unavailable") from exc
    if row is None:
        raise HTTPException(status_code=404, detail="decision not found")
    return dict(row)


@router.post("/decisions/{decision_id}/settle")
def settle(decision_id: str, sessions: int = Query(default=5, ge=1, le=60)) -> dict:
    outcome = settle_decision(decision_id, sessions=sessions)
    if outcome is None:
        raise HTTPException(status_code=422, detail="settlement data unavailable")
    return outcome


@router.get("/memory/lessons")
def memory_lessons(
    limit: int = Query(default=100, ge=1, le=500),
    before: Optional[date] = None,
    ticker: Optional[str] = None,
) -> dict:
    return {
        "lessons": list_lessons(
            limit=limit,
            before=before.isoformat() if before else None,
            ticker=ticker,
        )
    }
