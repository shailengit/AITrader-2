"""Factors and edge endpoints. IC runs are stubbed; review/residual are real."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import factors as factors_router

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


def test_the_factor_catalog_lists_the_slice(auth):
    r = client.get("/api/factors", headers=auth)
    assert r.status_code == 200
    names = {item["name"] for item in r.json()["factors"]}
    assert {"mom_20", "rsi_14", "volume_ratio_5_20"} <= names
    assert len(names) >= 12


def test_the_edge_criteria_are_exposed(auth):
    r = client.get("/api/edge/criteria", headers=auth)
    assert r.status_code == 200
    keys = {item["key"] for item in r.json()["criteria"]}
    assert {"lookahead", "risk", "oos"} <= keys


def test_reviewing_a_complete_draft_passes(auth):
    draft = {
        "hypothesis": "20-day highs on volume persist.",
        "lookahead_safe": True,
        "data_ready": True,
        "entry_rule": "Buy the next open.",
        "exit_rule": "Exit after 10 sessions.",
        "stop_loss": 0.08,
        "sizing": "Equal weight, five names.",
        "cost_bps": 5,
        "capacity_note": "Liquid S&P 1500 names.",
        "oos_plan": "Hold out 18 months.",
    }
    r = client.post("/api/edge/review", json={"draft": draft}, headers=auth)
    assert r.status_code == 200
    assert r.json()["verdict"] == "PASS"


def test_a_residual_regression_returns_alpha(auth):
    factor = [0.01 * ((-1) ** i) for i in range(30)]
    returns = [0.001 + 0.001 * ((-1) ** i) for i in range(30)]
    r = client.post(
        "/api/edge/residual",
        json={"returns": returns, "factors": {"f": factor}, "persist": False},
        headers=auth,
    )
    assert r.status_code == 200
    assert "alpha" in r.json()
    assert "alpha_t" in r.json()


def test_mismatched_series_are_rejected(auth):
    r = client.post(
        "/api/edge/residual",
        json={"returns": [0.01, 0.02], "factors": {"f": [0.01]}},
        headers=auth,
    )
    assert r.status_code == 422


def test_ic_is_delegated(auth, monkeypatch):
    monkeypatch.setattr(
        factors_router,
        "run_ic",
        lambda *args, **kwargs: {"as_of": "2026-11-30", "horizon": 5,
                                 "universe_size": 12, "factors": {"mom_20": {"ic_mean": 0.1}}},
    )
    r = client.post("/api/factors/ic", json={"as_of": "2026-11-30"}, headers=auth)
    assert r.status_code == 200
    assert r.json()["factors"]["mom_20"]["ic_mean"] == 0.1


def test_factors_require_auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    assert client.get("/api/factors").status_code == 401


def test_the_edge_pipeline_is_delegated(auth, monkeypatch):
    import app.services.edge.pipeline as pipeline

    monkeypatch.setattr(
        pipeline,
        "run_pipeline",
        lambda limit: [{"hypothesis_id": "h1", "review": {"verdict": "REVISE", "score": 70.0}}],
    )
    r = client.get("/api/edge/pipeline", headers=auth)
    assert r.status_code == 200
    assert r.json()["candidates"][0]["hypothesis_id"] == "h1"


def test_residual_rejects_an_oversized_series(auth):
    r = client.post(
        "/api/edge/residual",
        json={"returns": [0.0] * 5001, "factors": {"f": [0.0] * 5001}},
        headers=auth,
    )
    assert r.status_code == 422


def test_residual_rejects_too_few_points(auth):
    r = client.post(
        "/api/edge/residual",
        json={"returns": [0.01] * 5, "factors": {"f": [0.01] * 5}},
        headers=auth,
    )
    assert r.status_code == 422


def test_residual_rejects_too_many_factors(auth):
    factors = {f"f{i}": [0.01] * 30 for i in range(33)}
    r = client.post(
        "/api/edge/residual",
        json={"returns": [0.01] * 30, "factors": factors},
        headers=auth,
    )
    assert r.status_code == 422


def test_ic_request_rejects_too_many_tickers(auth):
    r = client.post(
        "/api/factors/ic",
        json={"tickers": [f"T{i}" for i in range(501)]},
        headers=auth,
    )
    assert r.status_code == 422


def test_ic_results_are_persisted_and_persistence_can_be_disabled(auth, monkeypatch):
    result = {"as_of": "2026-11-30", "start": "2025-07-18", "horizon": 5,
              "universe_size": 12, "factors": {"mom_20": {"ic_mean": 0.1, "n": 100}}}
    monkeypatch.setattr(factors_router, "run_ic", lambda *args, **kwargs: dict(result))
    calls = []
    monkeypatch.setattr(
        factors_router, "persist_ic", lambda payload, **kwargs: calls.append(payload) or {"rows": 1}
    )

    stored = client.post("/api/factors/ic", json={"as_of": "2026-11-30"}, headers=auth)
    assert stored.status_code == 200
    assert stored.json()["persisted"] == {"rows": 1}
    assert len(calls) == 1

    skipped = client.post(
        "/api/factors/ic", json={"as_of": "2026-11-30", "persist": False}, headers=auth
    )
    assert skipped.status_code == 200
    assert "persisted" not in skipped.json()
    assert len(calls) == 1


def test_residual_results_are_persisted(auth, monkeypatch):
    result = {"alpha": 0.001, "alpha_t": 2.0, "r2": 0.2, "n": 30,
              "maxlags": 5, "betas": {"f": 0.5}, "tstats": {"f": 1.5}}
    monkeypatch.setattr(factors_router, "residual_edge", lambda *args, **kwargs: dict(result))
    calls = []
    monkeypatch.setattr(
        factors_router, "persist_residual", lambda payload, **kwargs: calls.append(payload) or {"rows": 1}
    )
    r = client.post(
        "/api/edge/residual",
        json={"returns": [0.01] * 30, "factors": {"f": [0.01] * 30}},
        headers=auth,
    )
    assert r.status_code == 200
    assert r.json()["persisted"] == {"rows": 1}
    assert len(calls) == 1
