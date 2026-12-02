"""Concrete delivery channels.

Every channel returns a bool and never raises: a notification failure must not
break an intraday scan, a batch, or a watchdog.
"""
from __future__ import annotations

import logging
import os
import subprocess
from typing import Any, Callable, Optional

from app.services.notify.base import Notification, Severity

logger = logging.getLogger(__name__)

DEFAULT_HERMES_TARGET = "whatsapp:197255030173941@lid"


class NullChannel:
    """Accept everything and deliver nothing. Useful in tests and cron dry-runs."""

    name = "null"
    min_severity = Severity.DEBUG

    def send(self, notification: Notification) -> bool:
        return True


class WebhookChannel:
    """POST the notification as JSON to an arbitrary endpoint."""

    name = "webhook"

    def __init__(
        self,
        url: str,
        min_severity: Severity = Severity.INFO,
        client: Any = None,
        timeout: float = 10.0,
    ) -> None:
        self.url = url
        self.min_severity = min_severity
        self._client = client
        self.timeout = timeout

    def send(self, notification: Notification) -> bool:
        body = {
            "category": notification.category,
            "text": notification.text,
            "severity": notification.severity.name.lower(),
            "dedupe_key": notification.dedupe_key,
            "payload": notification.payload,
        }
        try:
            if self._client is not None:
                response = self._client.post(self.url, json=body)
            else:
                import httpx

                response = httpx.post(self.url, json=body, timeout=self.timeout)
            return 200 <= response.status_code < 300
        except Exception as exc:
            logger.warning("Webhook notification to %s failed: %s", self.url, exc)
            return False


class HermesChannel:
    """The established delivery path for the trading stack: ``hermes send``.

    This is the same CLI call the daily Alpaca report and Strategy Lab alerts
    use; extracting it keeps one subprocess path instead of several copies.
    """

    name = "hermes"

    def __init__(
        self,
        target: Optional[str] = None,
        exe: str = "hermes",
        min_severity: Severity = Severity.INFO,
        runner: Optional[Callable[..., Any]] = None,
        timeout: float = 30.0,
    ) -> None:
        self.target = target or os.getenv("STRATEGY_LAB_ALERT_TARGET", DEFAULT_HERMES_TARGET)
        self.exe = exe
        self.min_severity = min_severity
        self._runner = runner or subprocess.run
        self.timeout = timeout

    def send(self, notification: Notification) -> bool:
        argv = [self.exe, "send", "--to", self.target, notification.text]
        try:
            proc = self._runner(
                argv, capture_output=True, text=True, timeout=self.timeout
            )
        except Exception as exc:
            logger.warning("hermes notification failed: %s", exc)
            return False
        if proc.returncode != 0:
            logger.warning(
                "hermes notification exited %s: %s", proc.returncode, (proc.stderr or "")[:200]
            )
            return False
        return True
