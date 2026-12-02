"""Notification fan-out: routing, dedupe, quiet hours, and the two real channels.

The trading stack already pushes alerts through `hermes send` (WhatsApp) from
`strategy_lab_orchestrator._send_alert_message`. This package extracts that path
so every new surface (intel brief, intraday alerts, settlement failures) shares
one delivery mechanism instead of growing its own subprocess call.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from datetime import datetime
from typing import List, Optional

import httpx
import pytest

from app.services.notify import (
    HermesChannel,
    Notification,
    NotificationService,
    NullChannel,
    Severity,
    WebhookChannel,
)


class RecordingChannel:
    def __init__(self, name="rec", min_severity=Severity.DEBUG, fail=False):
        self.name = name
        self.min_severity = min_severity
        self.fail = fail
        self.sent: List[Notification] = []

    def send(self, notification: Notification) -> bool:
        if self.fail:
            raise RuntimeError("channel exploded")
        self.sent.append(notification)
        return True


class InMemoryLog:
    def __init__(self):
        self.keys: List[str] = []
        self.records = []

    def has_sent(self, dedupe_key: str) -> bool:
        return dedupe_key in self.keys

    def mark_sent(self, notification: Notification, delivered: bool) -> None:
        self.records.append((notification.dedupe_key, delivered))
        if notification.dedupe_key:
            self.keys.append(notification.dedupe_key)


def _service(channels, log=None, quiet_hours=None):
    return NotificationService(channels=channels, log=log, quiet_hours=quiet_hours)


def test_delivers_to_an_accepting_channel():
    chan = RecordingChannel()
    result = _service([chan]).emit(Notification(category="t", text="hello"))
    assert result.delivered is True
    assert [n.text for n in chan.sent] == ["hello"]


def test_skips_a_channel_whose_minimum_severity_is_higher():
    chan = RecordingChannel(min_severity=Severity.CRITICAL)
    result = _service([chan]).emit(Notification(category="t", text="info"))
    assert result.delivered is False
    assert chan.sent == []


def test_drops_a_duplicate_dedupe_key():
    log = InMemoryLog()
    chan = RecordingChannel()
    svc = _service([chan], log=log)
    first = svc.emit(Notification(category="t", text="a", dedupe_key="k1"))
    second = svc.emit(Notification(category="t", text="a", dedupe_key="k1"))
    assert first.delivered is True
    assert second.delivered is False
    assert second.reason == "duplicate"
    assert len(chan.sent) == 1


def test_quiet_hours_suppress_info_but_not_critical():
    chan = RecordingChannel()
    svc = _service([chan], quiet_hours=(22, 7))
    night = datetime(2026, 12, 1, 23, 30)

    assert svc.emit(Notification(category="t", text="info"), now=night).reason == "quiet_hours"
    assert chan.sent == []

    result = svc.emit(
        Notification(category="t", text="crash", severity=Severity.CRITICAL), now=night
    )
    assert result.delivered is True
    assert chan.sent[-1].text == "crash"


def test_quiet_hours_do_not_apply_during_the_day():
    chan = RecordingChannel()
    svc = _service([chan], quiet_hours=(22, 7))
    noon = datetime(2026, 12, 1, 12, 0)
    assert svc.emit(Notification(category="t", text="info"), now=noon).delivered is True


def test_a_failing_channel_does_not_stop_the_next_one():
    bad = RecordingChannel(name="bad", fail=True)
    good = RecordingChannel(name="good")
    result = _service([bad, good]).emit(Notification(category="t", text="x"))
    assert result.delivered is True
    assert result.channels_sent == ["good"]
    assert [n.text for n in good.sent] == ["x"]


def test_no_channels_is_reported_as_skipped():
    result = _service([]).emit(Notification(category="t", text="x"))
    assert result.delivered is False
    assert result.reason == "no_channels"


def test_null_channel_accepts_and_reports_nothing():
    assert NullChannel().send(Notification(category="t", text="x")) is True


def test_webhook_channel_posts_the_notification_as_json():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen["url"] = str(request.url)
        seen["payload"] = json.loads(request.content)
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    chan = WebhookChannel("https://hooks.example/abc", client=client)
    ok = chan.send(Notification(category="intraday", text="breakout", severity=Severity.WARNING))

    assert ok is True
    assert seen["url"] == "https://hooks.example/abc"
    assert seen["payload"]["text"] == "breakout"
    assert seen["payload"]["category"] == "intraday"
    assert seen["payload"]["severity"] == Severity.WARNING.name.lower()


def test_webhook_channel_reports_failure_on_non_2xx():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert WebhookChannel("https://hooks.example/abc", client=client).send(
        Notification(category="t", text="x")
    ) is False


def test_hermes_channel_invokes_the_cli_with_the_target():
    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)

        class P:
            returncode = 0
            stdout = ""
            stderr = ""

        return P()

    chan = HermesChannel(target="whatsapp:123@lid", runner=runner)
    assert chan.send(Notification(category="t", text="hello")) is True
    assert calls == [["hermes", "send", "--to", "whatsapp:123@lid", "hello"]]


def test_hermes_channel_reports_failure_when_the_cli_fails():
    def runner(argv, **kwargs):
        class P:
            returncode = 2
            stdout = ""
            stderr = "boom"

        return P()

    chan = HermesChannel(target="whatsapp:123@lid", runner=runner)
    assert chan.send(Notification(category="t", text="hello")) is False
