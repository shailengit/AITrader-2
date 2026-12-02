"""GitHub repository search — keyless, token raises the rate limit."""
from __future__ import annotations

import os
import time
from datetime import datetime

from app.services.intel.schema import IntelItem, SourceResult, SourceStatus
from app.services.intel.sources.base import SourceAdapter


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class GitHubAdapter(SourceAdapter):
    name = "github"
    reliability = 0.80
    requires_auth = False

    def __init__(self, client, base_url: str = "https://api.github.com") -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")

    def search(self, query: str, *, since: datetime, limit: int) -> SourceResult:
        started = time.perf_counter()
        headers = {"Accept": "application/vnd.github+json"}
        token = os.getenv("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        params = {
            "q": f"{query} pushed:>={since.date().isoformat()}",
            "sort": "stars",
            "order": "desc",
            "per_page": max(1, min(limit, 50)),
        }
        try:
            response = self.client.get(
                f"{self.base_url}/search/repositories", params=params, headers=headers
            )
        except Exception as exc:
            return SourceResult(
                source=self.name, status=SourceStatus.ERROR, error=str(exc),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        latency = int((time.perf_counter() - started) * 1000)
        if response.status_code == 403:
            return SourceResult(
                source=self.name, status=SourceStatus.RATE_LIMITED, degraded=True,
                error="403 rate limited", latency_ms=latency,
            )
        if response.status_code >= 400:
            return SourceResult(
                source=self.name, status=SourceStatus.ERROR,
                error=f"HTTP {response.status_code}", latency_ms=latency,
            )

        items = []
        for repo in (response.json() or {}).get("items", []):
            full_name = repo.get("full_name") or ""
            items.append(
                IntelItem(
                    source=self.name,
                    source_id=str(repo.get("id") or full_name),
                    url=repo.get("html_url") or f"https://github.com/{full_name}",
                    title=full_name,
                    snippet=repo.get("description") or "",
                    author=(repo.get("owner") or {}).get("login", ""),
                    published_at=_parse_ts(repo.get("pushed_at")),
                    engagement=float(repo.get("stargazers_count") or 0),
                )
            )
        return SourceResult(
            source=self.name, status=SourceStatus.OK, items=items, latency_ms=latency
        )
