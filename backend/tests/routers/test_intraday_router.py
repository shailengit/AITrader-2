"""Intraday desk endpoints. Data access is stubbed; the gate is the real code."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import intraday as intraday_router
from app.services.intraday.setups import SetupHit
from app.services.intraday.simulator import SimulationResult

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


@pytest.fixture
def stubbed(monkeypatch):
    service = intraday_router.intraday_service
    monkeypatch.setattr(service, "default_universe", lambda limit=200: ["AAA", "BBB"])
    monkeypatch.setattr(
        service,
        "scan_setups",
        lambda *args, **kwargs: [
            SetupHit(ticker="AAA", setup="breakout_20d", score=0.1,
                     trigger_price=10.0, metadata={"prior_high": 9.0})
        ],
    )
    monkeypatch.setattr(intraday_router, "persist_scan", lambda *args, **kwargs: "scan-1")


def test_scan_returns_candidates(auth, stubbed):
    r = client.post("/api/intraday/scan", json={"as_of": "2026-11-30"}, headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["n_candidates"] == 1
    assert body["setups"][0]["ticker"] == "AAA"
    assert body["scan_id"] == "scan-1"


def test_scan_requires_auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    assert client.post("/api/intraday/scan", json={}).status_code == 401


def test_plan_returns_the_trigger_and_plan(auth, monkeypatch):
    monkeypatch.setattr(
        intraday_router.intraday_service,
        "build_session_plan",
        lambda *args, **kwargs: {
            "ticker": "AAA", "triggered": True, "reason": None,
            "state": {"or_high": 10.0}, "plan": {"stop_price": 9.8},
        },
    )
    r = client.post(
        "/api/intraday/plan",
        json={"ticker": "AAA", "session_date": "2026-11-30"},
        headers=auth,
    )
    assert r.status_code == 200
    assert r.json()["plan"]["stop_price"] == 9.8


def test_plan_maps_a_rule_violation_to_422(auth, monkeypatch):
    def boom(*args, **kwargs):
        raise ValueError("stop must be below entry")

    monkeypatch.setattr(intraday_router.intraday_service, "build_session_plan", boom)
    r = client.post(
        "/api/intraday/plan", json={"ticker": "AAA", "session_date": "2026-11-30"},
        headers=auth,
    )
    assert r.status_code == 422


def _risk_payload(qty=100):
    return {
        "ticket": {"ticker": "AAA", "qty": qty, "entry": 10.0, "stop": 9.8, "target": 10.4},
        "state": {"equity": 100_000.0, "cash": 50_000.0},
        "now": "10:15",
    }


def test_risk_check_approves_a_clean_ticket(auth):
    r = client.post("/api/intraday/risk/check", json=_risk_payload(), headers=auth)
    assert r.status_code == 200
    assert r.json()["approved"] is True
    assert r.json()["checks"]["risk_per_trade"] is True


def test_risk_check_rejects_an_oversized_ticket(auth):
    r = client.post("/api/intraday/risk/check", json=_risk_payload(qty=1000), headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["approved"] is False
    assert "risk_per_trade" in body["reasons"]


def test_simulate_returns_the_verdict(auth, monkeypatch):
    monkeypatch.setattr(
        intraday_router.intraday_service,
        "time_machine",
        lambda *args, **kwargs: SimulationResult(
            status="ok", n_paths=200, n_sessions=25, hit_rate=0.42,
            breakeven_hit_rate=0.4, median_final=0.01, p05_final=-0.03,
            p95_final=0.05, verdict="leans",
        ),
    )
    r = client.post(
        "/api/intraday/simulate",
        json={"ticker": "AAA", "entry": 10.0, "stop": 9.0, "target": 11.0},
        headers=auth,
    )
    assert r.status_code == 200
    assert r.json()["verdict"] == "leans"
    assert r.json()["hit_rate"] == pytest.approx(0.42)
