"""Notification contracts: severity, payload, channel and log protocols."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Dict, List, Optional, Protocol


class Severity(IntEnum):
    """Ordered so a channel can declare the floor it accepts."""

    DEBUG = 10
    INFO = 20
    WARNING = 30
    CRITICAL = 40


@dataclass(frozen=True)
class Notification:
    category: str
    text: str
    severity: Severity = Severity.INFO
    dedupe_key: Optional[str] = None
    target: Optional[str] = None
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EmitResult:
    delivered: bool
    channels_sent: List[str] = field(default_factory=list)
    reason: Optional[str] = None


class NotificationChannel(Protocol):
    name: str
    min_severity: Severity

    def send(self, notification: Notification) -> bool:
        ...


class NotificationLog(Protocol):
    """Dedupe store. Implementations must never raise on read/write."""

    def has_sent(self, dedupe_key: str) -> bool:
        ...

    def mark_sent(self, notification: Notification, delivered: bool) -> None:
        ...
