"""Source health and the fanout orchestrator.

A dead source must never look like "no news found": the digest carries a status
for every source, and the orchestrator keeps going when one adapter raises.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from datetime import date, datetime, timezone

import pytest

from app.services.intel.health import SourceHealth
from app.services.intel.schema import IntelItem, SourceResult, SourceStatus
from app.services.intel.service import IntelService


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeAdapter:
    def __init__(self, name, items=None, status=SourceStatus.OK, boom=False):
        self.name = name
        self.reliability = 0.8
        self.requires_auth = False
        self.items = items or []
        self.status = status
        self.boom = boom
        self.calls = 0

    def search(self, query, *, since, limit):
        self.calls += 1
        if self.boom:
            raise RuntimeError("adapter blew up")
        return SourceResult(source=self.name, status=self.status, items=self.items)


def _item(url, source="hn", day=20):
    return IntelItem(
        source=source,
        source_id=url,
        url=url,
        title=url,
        published_at=datetime(2026, 11, day, tzinfo=timezone.utc),
    )


def test_health_starts_available():
    assert SourceHealth(clock=Clock()).is_available("hn") is True


def test_health_opens_the_circuit_after_the_failure_threshold():
    clock = Clock()
    health = SourceHealth(failure_threshold=3, cooldown_seconds=300, clock=clock)
    for _ in range(3):
        health.record("hn", ok=False)
    assert health.is_available("hn") is False


def test_health_closes_the_circuit_after_the_cooldown():
    clock = Clock()
    health = SourceHealth(failure_threshold=3, cooldown_seconds=300, clock=clock)
    for _ in range(3):
        health.record("hn", ok=False)
    clock.advance(301)
    assert health.is_available("hn") is True


def test_a_success_resets_the_failure_count():
    health = SourceHealth(failure_threshold=2, clock=Clock())
    health.record("hn", ok=False)
    health.record("hn", ok=True)
    health.record("hn", ok=False)
    assert health.is_available("hn") is True


def test_service_fans_out_and_fuses():
    service = IntelService([
        FakeAdapter("hn", [_item("https://a", "hn")]),
        FakeAdapter("github", [_item("https://a", "github")]),
    ])
    digest = service.search("gpu", as_of=date(2026, 12, 1), window_days=30)
    assert len(digest.fused) == 1
    assert set(digest.fused[0].sources) == {"hn", "github"}
    assert digest.source_status == {"hn": SourceStatus.OK, "github": SourceStatus.OK}


def test_a_raising_adapter_is_recorded_and_does_not_stop_the_others():
    ok = FakeAdapter("hn", [_item("https://a")])
    boom = FakeAdapter("github", boom=True)
    digest = IntelService([ok, boom]).search("gpu", as_of=date(2026, 12, 1))
    assert digest.source_status["github"] is SourceStatus.ERROR
    assert digest.source_status["hn"] is SourceStatus.OK
    assert len(digest.fused) == 1


def test_an_unavailable_source_is_skipped_as_disabled():
    clock = Clock()
    health = SourceHealth(failure_threshold=1, cooldown_seconds=600, clock=clock)
    health.record("github", ok=False)
    github = FakeAdapter("github")
    digest = IntelService([FakeAdapter("hn"), github], health=health).search(
        "gpu", as_of=date(2026, 12, 1)
    )
    assert digest.source_status["github"] is SourceStatus.DISABLED
    assert github.calls == 0


def test_out_of_window_items_are_placed_last():
    recent = _item("https://recent", day=25)
    old = _item("https://old", day=1)
    service = IntelService([FakeAdapter("hn", [old]), FakeAdapter("sec", [recent])])
    digest = service.search("gpu", as_of=date(2026, 12, 1), window_days=10)
    assert digest.fused[0].item.url == "https://recent"
    assert digest.fused[-1].in_window is False


def test_the_digest_carries_its_schema_version():
    digest = IntelService([FakeAdapter("hn")]).search("gpu", as_of=date(2026, 12, 1))
    assert digest.schema_version == "1.0"
    assert digest.window_days == 30
