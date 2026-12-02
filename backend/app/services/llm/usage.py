"""Persist LLM call telemetry. Failure-isolated: logging never breaks a run."""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def db_usage_log(record: dict) -> None:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO llm_call_log "
                    "(purpose, model_id, completion_tokens, ok, error) "
                    "VALUES (:purpose, :model, :tokens, :ok, :error)"
                ),
                {
                    "purpose": record.get("purpose", ""),
                    "model": record.get("model", ""),
                    "tokens": int(record.get("tokens") or 0),
                    "ok": bool(record.get("ok")),
                    "error": record.get("error"),
                },
            )
    except Exception as exc:
        logger.warning("llm_call_log write failed: %s", exc)
