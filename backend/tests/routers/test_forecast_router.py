"""Forecast endpoints. The provider run is stubbed; routing is real."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import forecast as forecast_router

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


def test_run_returns_the_forecast(auth, monkeypatch):
    monkeypatch.setattr(
        forecast_router,
        "run_forecast",
        lambda ticker, **kwargs: {
            "ticker": ticker,
            "as_of": kwargs.get("as_of"),
            "model": "naive_drift",
            "paths": [[100.0, 101.0]],
            "direction_prob": 0.6,
            "run_id": "f1",
            "stored": True,
        },
    )
    r = client.post(
        "/api/forecast/run",
        json={"ticker": "aapl", "as_of": "2026-11-30", "horizon": 2, "model": "naive"},
        headers=auth,
    )
    assert r.status_code == 200
    assert r.json()["ticker"] == "AAPL"
    assert r.json()["run_id"] == "f1"


def test_run_maps_a_provider_error_to_422(auth, monkeypatch):
    def boom(ticker, **kwargs):
        raise RuntimeError("disabled (set ENABLE_KRONOS=1 to enable)")

    monkeypatch.setattr(forecast_router, "run_forecast", boom)
    r = client.post("/api/forecast/run", json={"ticker": "AAPL", "model": "kronos"}, headers=auth)
    assert r.status_code == 422


def test_models_lists_the_offered_providers(auth):
    r = client.get("/api/forecast/models", headers=auth)
    assert r.status_code == 200
    names = {item["name"] for item in r.json()["models"]}
    assert {"naive_drift", "kronos-small"} <= names


def test_health_reports_naive_is_available(auth):
    r = client.get("/api/forecast/health", headers=auth)
    assert r.status_code == 200
    assert r.json()["naive_available"] is True


def test_forecast_requires_auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    assert client.post("/api/forecast/run", json={"ticker": "AAPL"}).status_code == 401


def test_accuracy_returns_the_summary_and_recent_rows(auth, monkeypatch):
    monkeypatch.setattr(
        forecast_router,
        "accuracy_summary",
        lambda **kwargs: {"kronos-small": {"n": 2, "hit_rate": 0.5, "coverage": 0.7}},
    )
    monkeypatch.setattr(
        forecast_router, "recent_outcomes", lambda **kwargs: [{"ticker": "AAPL"}]
    )
    r = client.get("/api/forecast/accuracy", headers=auth)
    assert r.status_code == 200
    assert r.json()["summary"]["kronos-small"]["n"] == 2
    assert r.json()["recent"][0]["ticker"] == "AAPL"
