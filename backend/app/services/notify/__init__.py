"""Outbound notifications: one delivery path for every surface."""
from app.services.notify.base import (
    EmitResult,
    Notification,
    NotificationChannel,
    NotificationLog,
    Severity,
)
from app.services.notify.channels import HermesChannel, NullChannel, WebhookChannel
from app.services.notify.service import (
    DbNotificationLog,
    NotificationService,
    default_service,
    notify,
)

__all__ = [
    "DbNotificationLog",
    "EmitResult",
    "HermesChannel",
    "Notification",
    "NotificationChannel",
    "NotificationLog",
    "NotificationService",
    "NullChannel",
    "Severity",
    "WebhookChannel",
    "default_service",
    "notify",
]
