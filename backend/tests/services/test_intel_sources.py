"""Keyless source adapters.

Network is faked with `httpx.MockTransport`; everything below it — URL building,
payload parsing, timestamp handling, and degradation — is the real code.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from datetime import datetime, timezone

import httpx
import pytest

from app.services.intel.sources.arxiv import ArxivAdapter
from app.services.intel.sources.github import GitHubAdapter
from app.services.intel.sources.hackernews import HackerNewsAdapter
from app.services.intel.sources.stocktwits import StockTwitsAdapter
from app.services.intel.schema import SourceStatus

SINCE = datetime(2026, 10, 1, tzinfo=timezone.utc)


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_hackernews_parses_stories():
    payload = {
        "hits": [
            {
                "objectID": "101",
                "title": "GPU demand is accelerating",
                "url": "https://example.com/gpu",
                "author": "pg",
                "created_at_i": 1763000000,
                "points": 250,
                "num_comments": 40,
            },
            {
                "objectID": "102",
                "title": "Ask HN: capex?",
                "url": None,
                "author": "someone",
                "created_at_i": 1763000100,
                "points": 5,
                "num_comments": 1,
            },
        ]
    }
    adapter = HackerNewsAdapter(client=_client(lambda req: httpx.Response(200, json=payload)))
    result = adapter.search("gpu", since=SINCE, limit=10)

    assert result.status is SourceStatus.OK
    assert len(result.items) == 2
    first = result.items[0]
    assert first.url == "https://example.com/gpu"
    assert first.engagement == 250
    assert first.published_at.tzinfo is not None
    # A story without a URL still gets a stable permalink.
    assert result.items[1].url == "https://news.ycombinator.com/item?id=102"


def test_hackernews_reports_an_http_failure_without_raising():
    adapter = HackerNewsAdapter(client=_client(lambda req: httpx.Response(503)))
    result = adapter.search("gpu", since=SINCE, limit=10)
    assert result.status is SourceStatus.ERROR
    assert result.items == []
    assert "503" in (result.error or "")


def test_github_parses_repositories_and_sends_the_token_when_present(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_test")
    seen = {}
    payload = {
        "items": [
            {
                "id": 7,
                "full_name": "acme/kronos",
                "html_url": "https://github.com/acme/kronos",
                "description": "Forecasting",
                "stargazers_count": 1200,
                "pushed_at": "2026-11-20T10:00:00Z",
                "owner": {"login": "acme"},
            }
        ]
    }

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        seen["query"] = str(request.url)
        return httpx.Response(200, json=payload)

    result = GitHubAdapter(client=_client(handler)).search("kronos", since=SINCE, limit=5)

    assert result.status is SourceStatus.OK
    assert result.items[0].url == "https://github.com/acme/kronos"
    assert result.items[0].engagement == 1200
    assert seen["auth"] == "Bearer ghp_test"
    assert "pushed" in seen["query"].lower()
    assert "2026-10-01" in seen["query"]


ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2601.00001v1</id>
    <title>Financial forecasting with foundation models</title>
    <summary>We study OHLCV tokenization.</summary>
    <published>2026-11-10T00:00:00Z</published>
    <updated>2026-11-11T00:00:00Z</updated>
    <author><name>A. Researcher</name></author>
  </entry>
</feed>
"""


def test_arxiv_parses_atom_entries():
    adapter = ArxivAdapter(client=_client(lambda req: httpx.Response(200, text=ATOM)))
    result = adapter.search("financial forecasting", since=SINCE, limit=5)

    assert result.status is SourceStatus.OK
    item = result.items[0]
    assert item.title == "Financial forecasting with foundation models"
    assert item.url == "http://arxiv.org/abs/2601.00001v1"
    assert item.author == "A. Researcher"
    assert item.published_at.year == 2026


def test_stocktwits_is_symbol_only_and_skips_a_topic_query():
    adapter = StockTwitsAdapter(client=_client(lambda req: httpx.Response(200, json={"messages": []})))
    result = adapter.search("ai capex acceleration", since=SINCE, limit=10)
    assert result.status is SourceStatus.DISABLED
    assert "symbol" in (result.error or "").lower()


def test_stocktwits_parses_messages_for_a_ticker():
    payload = {
        "messages": [
            {
                "id": 99,
                "body": "NVDA to the moon",
                "created_at": "2026-11-25T15:30:00Z",
                "user": {"username": "trader1"},
            }
        ]
    }
    adapter = StockTwitsAdapter(client=_client(lambda req: httpx.Response(200, json=payload)))
    result = adapter.search("NVDA", since=SINCE, limit=10)

    assert result.status is SourceStatus.OK
    assert result.items[0].url == "https://stocktwits.com/message/99"
    assert result.items[0].author == "trader1"


def test_stocktwits_reports_rate_limit_as_a_degraded_state():
    adapter = StockTwitsAdapter(client=_client(lambda req: httpx.Response(429)))
    result = adapter.search("NVDA", since=SINCE, limit=10)
    assert result.status is SourceStatus.RATE_LIMITED
    assert result.degraded is True
