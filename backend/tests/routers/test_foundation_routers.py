"""HTTP surface for the trading calendar and notification test hook."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clear_rate_limit():
    """The token bucket is process-global; other tests exhaust it for 'testclient'."""
    from app.services import rate_limiter

    rate_limiter._rate_limit_store.clear()
    yield
    rate_limiter._rate_limit_store.clear()


@pytest.fixture
def auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    return {"X-API-Token": "test-token"}


def test_calendar_today_reports_the_session(auth):
    r = client.get("/api/calendar/today", headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert {"date", "is_trading_day", "is_early_close", "open", "close", "flat_by"} <= set(body)


def test_calendar_days_returns_only_trading_days(auth):
    r = client.get(
        "/api/calendar/days",
        params={"start": "2026-11-23", "end": "2026-11-30"},
        headers=auth,
    )
    assert r.status_code == 200
    days = r.json()["days"]
    assert [d["date"] for d in days] == [
        "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-27", "2026-11-30",
    ]
    assert days[3]["is_early_close"] is True


def test_calendar_days_rejects_an_inverted_range(auth):
    r = client.get(
        "/api/calendar/days",
        params={"start": "2026-12-01", "end": "2026-11-01"},
        headers=auth,
    )
    assert r.status_code == 422


def test_calendar_requires_auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    assert client.get("/api/calendar/today").status_code == 401


def test_notify_test_is_dry_run_by_default(auth):
    r = client.post("/api/notify/test", json={"text": "hello"}, headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["delivered"] is False
    assert body["reason"] == "dry_run"


def test_notify_test_validates_the_payload(auth):
    r = client.post("/api/notify/test", json={"text": ""}, headers=auth)
    assert r.status_code == 422


def test_notify_events_lists_an_array(auth):
    r = client.get("/api/notify/events", headers=auth)
    assert r.status_code == 200
    assert isinstance(r.json()["events"], list)
