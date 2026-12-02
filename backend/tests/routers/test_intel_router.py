"""Research Desk HTTP surface. The fanout is stubbed; fusion/persistence are real."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import intel as intel_router
from app.services.intel.schema import IntelItem, SourceResult, SourceStatus
from app.services.intel.service import IntelService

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


class FakeAdapter:
    name = "hn"
    reliability = 0.85
    requires_auth = False

    def search(self, query, *, since, limit):
        return SourceResult(
            source=self.name,
            status=SourceStatus.OK,
            items=[
                IntelItem(
                    source=self.name,
                    source_id="1",
                    url="https://example.com/a",
                    title="GPU demand",
                    published_at=datetime(2026, 11, 25, tzinfo=timezone.utc),
                )
            ],
        )


@pytest.fixture
def stubbed(monkeypatch):
    monkeypatch.setattr(
        intel_router, "_service_factory", lambda: IntelService([FakeAdapter()])
    )


def test_search_returns_a_digest(auth, stubbed):
    r = client.post(
        "/api/intel/search",
        json={"query": "gpu", "as_of": "2026-12-01", "window_days": 30},
        headers=auth,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["query"] == "gpu"
    assert body["schema_version"] == "1.0"
    assert body["fused"][0]["item"]["title"] == "GPU demand"
    assert body["source_status"] == {"hn": "ok"}


def test_search_rejects_a_blank_query(auth, stubbed):
    r = client.post("/api/intel/search", json={"query": ""}, headers=auth)
    assert r.status_code == 422


def test_search_requires_auth(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "test-token")
    assert client.post("/api/intel/search", json={"query": "gpu"}).status_code == 401


def test_sources_lists_the_configured_adapters(auth, stubbed):
    r = client.get("/api/intel/sources", headers=auth)
    assert r.status_code == 200
    assert "hn" in r.json()["sources"]


def test_queries_degrades_to_an_empty_list_without_the_table(auth):
    r = client.get("/api/intel/queries", headers=auth)
    assert r.status_code == 200
    assert isinstance(r.json()["queries"], list)


def test_health_reports_each_source(auth, stubbed):
    r = client.get("/api/intel/health", headers=auth)
    assert r.status_code == 200
    assert r.json()["health"]["hn"]["available"] is True
