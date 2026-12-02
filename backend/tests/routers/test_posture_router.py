"""Market posture endpoints. The snapshot build is stubbed; caching logic is real."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.markov import posture_service
from app.services.markov.posture_service import PostureSnapshot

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


def snapshot():
    return PostureSnapshot(
        as_of="2026-11-30",
        breadth_score=62.5,
        pct_above_ma20=70.0,
        pct_above_ma50=60.0,
        pct_above_ma200=55.0,
        uptrend_ratio=48.0,
        ftd_date="2026-11-20",
        ftd_status="confirmed",
        distribution_count=2,
        distribution_status="NORMAL",
        top_risk=22.0,
        top_status="LOW",
        universe_size=500,
    )


def test_today_returns_the_cached_row(auth, monkeypatch):
    monkeypatch.setattr(posture_service, "latest_snapshot", lambda: {"date": "2026-11-30"})
    r = client.get("/api/posture/today", headers=auth)
    assert r.status_code == 200
    assert r.json()["cached"] is True
    assert r.json()["posture"]["date"] == "2026-11-30"


def test_today_computes_and_persists_when_the_cache_is_empty(auth, monkeypatch):
    monkeypatch.setattr(posture_service, "latest_snapshot", lambda: None)
    monkeypatch.setattr(posture_service, "compute_snapshot", lambda *a, **k: snapshot())
    monkeypatch.setattr(posture_service, "persist_snapshot", lambda snap: True)

    r = client.get("/api/posture/today", headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["cached"] is False
    assert body["stored"] is True
    assert body["posture"]["breadth_score"] == pytest.approx(62.5)


def test_refresh_forces_a_recompute(auth, monkeypatch):
    monkeypatch.setattr(posture_service, "latest_snapshot", lambda: {"date": "2026-11-30"})
    monkeypatch.setattr(posture_service, "compute_snapshot", lambda *a, **k: snapshot())
    monkeypatch.setattr(posture_service, "persist_snapshot", lambda snap: True)
    r = client.get("/api/posture/today", params={"refresh": "true"}, headers=auth)
    assert r.json()["cached"] is False


def test_history_returns_a_list(auth, monkeypatch):
    monkeypatch.setattr(posture_service, "history", lambda days: [{"date": "2026-11-30"}])
    r = client.get("/api/posture/history", headers=auth)
    assert r.status_code == 200
    assert r.json()["days"] == [{"date": "2026-11-30"}]


def test_posture_requires_auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    assert client.get("/api/posture/today").status_code == 401
