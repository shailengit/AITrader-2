"""Screener pack endpoints. The runner is stubbed; routing and validation are real."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import packs as packs_router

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


def test_listing_returns_the_packs(auth, monkeypatch):
    monkeypatch.setattr(
        packs_router,
        "list_packs",
        lambda: [{"slug": "vcp", "title": "VCP", "description": "d"}],
    )
    r = client.get("/api/screener/packs", headers=auth)
    assert r.status_code == 200
    assert r.json()["packs"][0]["slug"] == "vcp"


def test_running_a_pack_returns_hits(auth, monkeypatch):
    monkeypatch.setattr(
        packs_router,
        "run_pack",
        lambda slug, **kwargs: {
            "pack": slug,
            "as_of": kwargs.get("as_of"),
            "universe_size": 2,
            "n_hits": 1,
            "results": [{"ticker": "AAA", "score": 80.0, "reasons": [], "metrics": {}}],
            "run_id": "run-1",
            "stored": True,
        },
    )
    r = client.post(
        "/api/screener/packs/vcp/run", json={"as_of": "2026-11-30"}, headers=auth
    )
    assert r.status_code == 200
    assert r.json()["n_hits"] == 1
    assert r.json()["run_id"] == "run-1"


def test_an_unknown_pack_is_a_404(auth, monkeypatch):
    def boom(slug, **kwargs):
        raise ValueError(f"unknown pack: {slug}")

    monkeypatch.setattr(packs_router, "run_pack", boom)
    r = client.post("/api/screener/packs/nope/run", json={}, headers=auth)
    assert r.status_code == 404


def test_packs_require_auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    assert client.get("/api/screener/packs").status_code == 401
