"""Point-in-time lesson memory.

The rule that matters: a run at date D may only see lessons whose own `as_of_date`
is strictly before D. A lesson written after D would leak the future into a
historical backtest, so the DB query enforces it as well as `filter_lessons`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Lesson:
    ticker: str
    lesson_text: str
    as_of_date: str
    source_decision_id: Optional[str] = None
    tags: Tuple[str, ...] = field(default_factory=tuple)


def filter_lessons(
    lessons: Sequence[Lesson],
    *,
    ticker: str,
    as_of: str,
    same_ticker: int = 5,
    cross_ticker: int = 3,
) -> Tuple[List[Lesson], List[Lesson]]:
    eligible = [lesson for lesson in lessons if str(lesson.as_of_date) < str(as_of)]
    wanted = ticker.upper()
    same = [lesson for lesson in eligible if lesson.ticker.upper() == wanted][:same_ticker]
    cross = [lesson for lesson in eligible if lesson.ticker.upper() != wanted][:cross_ticker]
    return same, cross


def retrieve_lessons(
    ticker: str,
    as_of: str,
    *,
    same_ticker: int = 5,
    cross_ticker: int = 3,
    session=None,
) -> Tuple[List[Lesson], List[Lesson]]:
    """Read lessons strictly before `as_of`. Failure-isolated: returns empty."""
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        owns = session is None
        db = session or SessionLocal()
        try:
            rows = db.execute(
                text(
                    "SELECT ticker, lesson_text, as_of_date::text, source_decision_id::text "
                    "FROM memory_lesson WHERE as_of_date < :as_of "
                    "ORDER BY as_of_date DESC LIMIT :limit"
                ),
                {"as_of": as_of, "limit": same_ticker + cross_ticker + 20},
            ).all()
        finally:
            if owns:
                db.close()
        lessons = [
            Lesson(
                ticker=row[0],
                lesson_text=row[1],
                as_of_date=row[2],
                source_decision_id=row[3],
            )
            for row in rows
        ]
        return filter_lessons(
            lessons,
            ticker=ticker,
            as_of=as_of,
            same_ticker=same_ticker,
            cross_ticker=cross_ticker,
        )
    except Exception as exc:
        logger.warning("lesson retrieval failed: %s", exc)
        return [], []


def list_lessons(
    *,
    limit: int = 100,
    before: Optional[str] = None,
    ticker: Optional[str] = None,
) -> List[dict]:
    """Read recent lessons for the UI. `before` enforces the point-in-time filter."""
    try:
        from sqlalchemy import text

        from app.db.database import engine

        clauses = []
        params: dict = {"limit": max(1, min(limit, 500))}
        if before:
            clauses.append("as_of_date < :before")
            params["before"] = before
        if ticker:
            clauses.append("ticker = :ticker")
            params["ticker"] = ticker.upper()
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id::text, ticker, lesson_text, tags, as_of_date::text, "
                    "source_decision_id::text, created_at "
                    f"FROM memory_lesson {where} ORDER BY as_of_date DESC LIMIT :limit"
                ),
                params,
            ).mappings().all()
        return [dict(row) for row in rows]
    except Exception as exc:
        logger.warning("lesson listing failed: %s", exc)
        return []


def write_lesson(
    *,
    ticker: str,
    lesson_text: str,
    as_of_date: str,
    source_decision_id: Optional[str] = None,
    tags: Optional[List[str]] = None,
    model_id: str = "",
    session=None,
) -> bool:
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        owns = session is None
        db = session or SessionLocal()
        try:
            db.execute(
                text(
                    "INSERT INTO memory_lesson "
                    "(ticker, lesson_text, as_of_date, source_decision_id, tags, model_id) "
                    "VALUES (:ticker, :lesson_text, :as_of_date, :source_decision_id, "
                    "        :tags, :model_id)"
                ),
                {
                    "ticker": ticker.upper(),
                    "lesson_text": lesson_text,
                    "as_of_date": as_of_date,
                    "source_decision_id": source_decision_id,
                    "tags": tags or [],
                    "model_id": model_id,
                },
            )
            db.commit()
        finally:
            if owns:
                db.close()
        return True
    except Exception as exc:
        logger.warning("lesson write failed: %s", exc)
        return False
