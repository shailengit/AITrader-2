"""Hacker News (Algolia) — keyless, engagement-ranked."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from app.services.intel.schema import IntelItem, SourceResult, SourceStatus
from app.services.intel.sources.base import SourceAdapter


class HackerNewsAdapter(SourceAdapter):
    name = "hn"
    reliability = 0.85
    requires_auth = False

    def __init__(self, client, base_url: str = "https://hn.algolia.com/api/v1") -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")

    def search(self, query: str, *, since: datetime, limit: int) -> SourceResult:
        started = time.perf_counter()
        params = {
            "query": query,
            "tags": "story",
            "hitsPerPage": max(1, min(limit, 50)),
            "numericFilters": f"created_at_i>{int(since.timestamp())}",
        }
        try:
            response = self.client.get(f"{self.base_url}/search", params=params)
        except Exception as exc:
            return SourceResult(
                source=self.name, status=SourceStatus.ERROR, error=str(exc),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        latency = int((time.perf_counter() - started) * 1000)
        if response.status_code == 429:
            return SourceResult(
                source=self.name, status=SourceStatus.RATE_LIMITED, degraded=True,
                error="429 rate limited", latency_ms=latency,
            )
        if response.status_code >= 400:
            return SourceResult(
                source=self.name, status=SourceStatus.ERROR,
                error=f"HTTP {response.status_code}", latency_ms=latency,
            )

        items = []
        for hit in (response.json() or {}).get("hits", []):
            object_id = str(hit.get("objectID") or "")
            url = hit.get("url") or f"https://news.ycombinator.com/item?id={object_id}"
            created = hit.get("created_at_i")
            items.append(
                IntelItem(
                    source=self.name,
                    source_id=object_id,
                    url=url,
                    title=hit.get("title") or f"HN story {object_id}",
                    author=hit.get("author") or "",
                    published_at=(
                        datetime.fromtimestamp(int(created), tz=timezone.utc)
                        if created else None
                    ),
                    engagement=float(hit.get("points") or 0),
                    metadata={"num_comments": hit.get("num_comments")},
                )
            )
        return SourceResult(
            source=self.name, status=SourceStatus.OK, items=items, latency_ms=latency
        )
