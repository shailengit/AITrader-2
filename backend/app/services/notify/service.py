"""Routing, quiet hours and dedupe for outbound notifications."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Iterable, Optional, Sequence, Tuple

from app.services.notify.base import (
    EmitResult,
    Notification,
    NotificationChannel,
    NotificationLog,
    Severity,
)

logger = logging.getLogger(__name__)


def _in_quiet_hours(hour: int, window: Tuple[int, int]) -> bool:
    start, end = window
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


class NotificationService:
    def __init__(
        self,
        channels: Iterable[NotificationChannel],
        log: Optional[NotificationLog] = None,
        quiet_hours: Optional[Tuple[int, int]] = None,
    ) -> None:
        self.channels: Sequence[NotificationChannel] = list(channels)
        self.log = log
        self.quiet_hours = quiet_hours

    def emit(
        self, notification: Notification, now: Optional[datetime] = None
    ) -> EmitResult:
        if (
            self.quiet_hours is not None
            and notification.severity < Severity.CRITICAL
            and _in_quiet_hours((now or datetime.now()).hour, self.quiet_hours)
        ):
            return EmitResult(delivered=False, reason="quiet_hours")

        if notification.dedupe_key and self.log is not None:
            if self.log.has_sent(notification.dedupe_key):
                return EmitResult(delivered=False, reason="duplicate")

        if not self.channels:
            return EmitResult(delivered=False, reason="no_channels")

        sent = []
        for channel in self.channels:
            if notification.severity < channel.min_severity:
                continue
            try:
                ok = channel.send(notification)
            except Exception as exc:
                logger.warning("Channel %s raised: %s", channel.name, exc)
                ok = False
            if ok:
                sent.append(channel.name)

        delivered = bool(sent)
        if delivered and notification.dedupe_key and self.log is not None:
            self.log.mark_sent(notification, delivered=True)
        return EmitResult(
            delivered=delivered,
            channels_sent=sent,
            reason=None if delivered else "undelivered",
        )


class DbNotificationLog:
    """Postgres-backed dedupe store. Failure-isolated like the Coach journal."""

    def __init__(self, session_factory=None) -> None:
        self._session_factory = session_factory

    def _session(self):
        if self._session_factory is not None:
            return self._session_factory()
        from app.db.database import SessionLocal

        return SessionLocal()

    def has_sent(self, dedupe_key: str) -> bool:
        try:
            from sqlalchemy import text

            with self._session() as session:
                row = session.execute(
                    text(
                        "SELECT 1 FROM notification_event "
                        "WHERE dedupe_key = :k AND status = 'sent' LIMIT 1"
                    ),
                    {"k": dedupe_key},
                ).first()
                return row is not None
        except Exception as exc:
            logger.warning("notification dedupe read failed: %s", exc)
            return False

    def mark_sent(self, notification: Notification, delivered: bool) -> None:
        try:
            from sqlalchemy import text

            with self._session() as session:
                session.execute(
                    text(
                        "INSERT INTO notification_event "
                        "(channel, category, severity, dedupe_key, payload, status, sent_at) "
                        "VALUES (:channel, :category, :severity, :dedupe_key, "
                        "CAST(:payload AS jsonb), :status, now()) "
                        "ON CONFLICT (dedupe_key) DO NOTHING"
                    ),
                    {
                        "channel": "multi",
                        "category": notification.category,
                        "severity": notification.severity.name.lower(),
                        "dedupe_key": notification.dedupe_key,
                        "payload": json.dumps(notification.payload),
                        "status": "sent" if delivered else "failed",
                    },
                )
                session.commit()
        except Exception as exc:
            logger.warning("notification dedupe write failed: %s", exc)


def default_service() -> NotificationService:
    """Build the process-wide service from the environment."""
    import os

    from app.services.notify.channels import HermesChannel, WebhookChannel

    channels = [HermesChannel()]
    webhook = os.getenv("NOTIFY_WEBHOOK_URL")
    if webhook:
        channels.append(WebhookChannel(webhook))
    return NotificationService(channels=channels, log=DbNotificationLog())


def notify(
    category: str,
    text: str,
    severity: Severity = Severity.INFO,
    dedupe_key: Optional[str] = None,
    payload: Optional[dict] = None,
) -> EmitResult:
    """Module-level convenience for services that do not own a channel list."""
    return default_service().emit(
        Notification(
            category=category,
            text=text,
            severity=severity,
            dedupe_key=dedupe_key,
            payload=payload or {},
        )
    )
