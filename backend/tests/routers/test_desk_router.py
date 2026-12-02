"""Desk/decision/memory endpoints. Heavy services are stubbed."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import desk as desk_router

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clear_rate_limit():
    from app.services import rate_limiter

    rate_limiter._rate_limit_store.clear()
    yield
    rate_limiter._rate_limit_store.clear()


@pytest.fixture
def auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    return {"X-API-Token": "test-token"}


def test_desk_run_returns_the_result(auth, monkeypatch):
    monkeypatch.setattr(
        desk_router,
        "run_desk",
        lambda ticker, **kwargs: {"ticker": ticker, "as_of": kwargs.get("as_of"),
                                  "memo": "memo", "dashboard": {}, "run_id": "r1"},
    )
    r = client.post("/api/desk/run", json={"ticker": "aapl", "as_of": "2026-11-30"}, headers=auth)
    assert r.status_code == 200
    assert r.json()["ticker"] == "AAPL"
    assert r.json()["run_id"] == "r1"


def test_decisions_list_degrades_to_an_empty_list(auth):
    r = client.get("/api/decisions", headers=auth)
    assert r.status_code == 200
    assert isinstance(r.json()["decisions"], list)


def test_settlement_unavailable_is_a_422(auth, monkeypatch):
    monkeypatch.setattr(desk_router, "settle_decision", lambda *a, **k: None)
    r = client.post("/api/decisions/abc/settle", headers=auth)
    assert r.status_code == 422


def test_settlement_returns_the_outcome(auth, monkeypatch):
    monkeypatch.setattr(
        desk_router,
        "settle_decision",
        lambda *a, **k: {"decision_return": 0.05, "alpha": 0.04, "hit": True},
    )
    r = client.post("/api/decisions/abc/settle", params={"sessions": 5}, headers=auth)
    assert r.status_code == 200
    assert r.json()["hit"] is True


def test_lessons_returns_a_list(auth, monkeypatch):
    monkeypatch.setattr(desk_router, "list_lessons", lambda **kwargs: [{"ticker": "AAA"}])
    r = client.get("/api/memory/lessons", headers=auth)
    assert r.status_code == 200
    assert r.json()["lessons"] == [{"ticker": "AAA"}]


def test_desk_requires_auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    assert client.post("/api/desk/run", json={"ticker": "AAPL"}).status_code == 401
