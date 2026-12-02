"""Notification administration: a safe test hook and the delivery log."""
from __future__ import annotations

import logging

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.notify import Notification, Severity, default_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notify", tags=["Notify"])


class TestNotification(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    severity: str = "info"
    # Sending a real message is an outward-facing action: make it explicit.
    dry_run: bool = True


@router.post("/test")
def send_test(request: TestNotification) -> dict:
    severity = getattr(Severity, request.severity.upper(), Severity.INFO)
    if request.dry_run:
        return {"delivered": False, "reason": "dry_run", "channels": []}
    result = default_service().emit(
        Notification(category="manual_test", text=request.text, severity=severity)
    )
    return {
        "delivered": result.delivered,
        "reason": result.reason,
        "channels": result.channels_sent,
    }


@router.get("/events")
def events(limit: int = 50) -> dict:
    limit = max(1, min(limit, 500))
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id::text, channel, category, severity, dedupe_key, status, "
                    "sent_at, created_at "
                    "FROM notification_event ORDER BY created_at DESC LIMIT :n"
                ),
                {"n": limit},
            ).mappings().all()
        return {"events": [dict(row) for row in rows]}
    except Exception as exc:
        logger.warning("notification_event read failed: %s", exc)
        return {"events": [], "degraded": True}
