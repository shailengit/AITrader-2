"""StockTwits — keyless public symbol stream.

StockTwits has no topic search, only per-symbol streams. Asked about a topic it
reports DISABLED rather than inventing results; that honesty is the point.
"""
from __future__ import annotations

import re
import time
from datetime import datetime

from app.services.intel.schema import IntelItem, SourceResult, SourceStatus
from app.services.intel.sources.base import SourceAdapter

_SYMBOL_RE = re.compile(r"^[A-Za-z]{1,5}$")


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class StockTwitsAdapter(SourceAdapter):
    name = "stocktwits"
    reliability = 0.60
    requires_auth = False

    def __init__(self, client, base_url: str = "https://api.stocktwits.com/api/2") -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")

    def search(self, query: str, *, since: datetime, limit: int) -> SourceResult:
        started = time.perf_counter()
        symbol = query.strip().upper()
        if not _SYMBOL_RE.match(symbol):
            return SourceResult(
                source=self.name,
                status=SourceStatus.DISABLED,
                degraded=True,
                error="stocktwits is symbol-only; pass a ticker, not a topic",
            )
        try:
            response = self.client.get(
                f"{self.base_url}/streams/symbol/{symbol}.json",
                params={"limit": max(1, min(limit, 30))},
            )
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
        for message in (response.json() or {}).get("messages", []):
            message_id = message.get("id")
            body = message.get("body") or ""
            items.append(
                IntelItem(
                    source=self.name,
                    source_id=str(message_id),
                    url=f"https://stocktwits.com/message/{message_id}",
                    title=body[:140],
                    snippet=body,
                    author=(message.get("user") or {}).get("username", ""),
                    published_at=_parse_ts(message.get("created_at")),
                )
            )
        return SourceResult(
            source=self.name, status=SourceStatus.OK, items=items, latency_ms=latency
        )
